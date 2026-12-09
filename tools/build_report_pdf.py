"""
build_report_pdf.py  —  render a Markdown report to PDF with headless Edge / Chrome.

    python tools/build_report_pdf.py Milestone-3-Deliverables/Milestone.3.IER.DWH.Report.md

Writes the PDF next to the .md (same name). Relative image paths resolve against the
.md's folder. Lines like "[SCREENSHOT: ...]" are shown as grey placeholder boxes.
Deps: markdown (pip install markdown); Edge or Chrome installed. No LaTeX needed.
"""
import re
import subprocess
import sys
import tempfile
from pathlib import Path

import markdown

BROWSERS = [
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    "/mnt/c/Program Files (x86)/Microsoft/Edge/Application/msedge.exe",
    "/mnt/c/Program Files/Microsoft/Edge/Application/msedge.exe",
    "/mnt/c/Program Files/Google/Chrome/Application/chrome.exe",
    "/usr/bin/google-chrome", "/usr/bin/chromium", "/usr/bin/microsoft-edge",
]

CSS = """
@page { size: A4; margin: 18mm 16mm; }
body { font-family: 'Segoe UI', 'Helvetica Neue', Arial, sans-serif; font-size: 10pt;
       line-height: 1.45; color: #1b2733; }
h1 { font-size: 19pt; color: #1f3d5c; margin: 0 0 6pt; }
h2 { font-size: 13.5pt; color: #1f3d5c; border-bottom: 1.5px solid #1f3d5c;
     padding-bottom: 2pt; margin-top: 16pt; page-break-after: avoid; }
h3 { font-size: 11pt; color: #1f3d5c; page-break-after: avoid; }
table { border-collapse: collapse; width: 100%; font-size: 8.5pt; margin: 6pt 0;
        page-break-inside: auto; }
tr { page-break-inside: avoid; }
th { background: #1f3d5c; color: #fff; text-align: left; padding: 3pt 5pt; }
td { border-bottom: 0.5px solid #c9d2db; padding: 3pt 5pt; vertical-align: top; }
tr:nth-child(even) td { background: #f4f7fa; }
code { font-family: Consolas, 'Courier New', monospace; font-size: 8.5pt;
       background: #eef2f6; padding: 0 2px; border-radius: 2px; }
pre { background: #eef2f6; padding: 6pt; font-size: 8pt; white-space: pre-wrap; }
pre code, th code { background: none; color: inherit; }
blockquote { border-left: 3px solid #c8643b; margin: 8pt 0; padding: 2pt 10pt;
             background: #fbf4f0; }
img { max-width: 100%; display: block; margin: 6pt auto; page-break-inside: avoid; }
hr { border: none; border-top: 0.5px solid #c9d2db; margin: 10pt 0; }
.shot { border: 1px dashed #9aa7b4; color: #5b6b7a; background: #f6f8fa; padding: 14pt;
        text-align: center; font-style: italic; margin: 6pt 0; page-break-inside: avoid; }
"""


def main():
    md_path = Path(sys.argv[1]).resolve()
    out = md_path.with_suffix(".pdf")
    text = md_path.read_text(encoding="utf-8")
    text = re.sub(r"^\[SCREENSHOT: (.*)\]\s*$",
                  lambda m: f'<div class="shot">Screenshot: {m.group(1)}</div>',
                  text, flags=re.M)
    body = markdown.markdown(text, extensions=["tables", "fenced_code", "sane_lists"])
    html = (f'<!DOCTYPE html><html><head><meta charset="utf-8">'
            f'<base href="{md_path.parent.as_uri()}/"><style>{CSS}</style></head>'
            f'<body>{body}</body></html>')
    browser = next((b for b in BROWSERS if Path(b).exists()), None)
    if not browser:
        sys.exit("no Edge / Chrome found")
    with tempfile.TemporaryDirectory() as tmp:
        page = Path(tmp) / "report.html"
        page.write_text(html, encoding="utf-8")
        subprocess.run([browser, "--headless=new", "--disable-gpu", "--no-pdf-header-footer",
                        "--allow-file-access-from-files", f"--user-data-dir={tmp}/profile",
                        f"--print-to-pdf={out}", page.as_uri()],
                       check=True, capture_output=True, timeout=180)
    print(f"wrote {out} ({out.stat().st_size / 1024:.0f} KB)")


if __name__ == "__main__":
    main()
