"""Render the social preview image (docs/assets/og.png, 1200x630) with Playwright.

    python tools/make_og.py
"""
import base64
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
# inline as data URI: pages made with set_content may not load file:// URLs
FINO = "data:image/webp;base64," + base64.b64encode((ROOT / "docs" / "assets" / "fino" / "servieren.webp").read_bytes()).decode()
OUT = ROOT / "docs" / "assets" / "og.png"

HTML = f"""<!doctype html><html><head><meta charset="utf-8">
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Archivo:wdth,wght@62..125,400..900&display=block">
<style>
  body {{ margin:0; width:1200px; height:630px; background:#d8d8de; font-family:Archivo,sans-serif; color:#1d1d4b;
         display:flex; align-items:center; overflow:hidden; }}
  .text {{ padding-left:84px; flex:1; }}
  h1 {{ margin:0; font-size:92px; line-height:.95; font-weight:800; font-variation-settings:"wdth" 125; letter-spacing:-.02em; }}
  p {{ margin:28px 0 0; font-size:32px; color:#5e5e7c; max-width:20ch; line-height:1.25; }}
  .keys {{ display:flex; gap:14px; margin-top:40px; }}
  .key {{ display:flex; align-items:center; gap:12px; padding:14px 24px; font-size:26px; font-weight:600;
          font-variation-settings:"wdth" 90; background:#f3f3f6; border:1px solid #c8c8d4; border-radius:8px;
          box-shadow:0 6px 0 #babac6; }}
  .led {{ width:12px; height:12px; border-radius:50%; background:#ff5a1f; box-shadow:0 0 10px 2px rgb(255 90 31/.7); }}
  img {{ width:470px; margin-right:56px; rotate:-5deg; filter:drop-shadow(0 4px 0 rgb(29 29 75/.22)); }}
</style></head><body>
  <div class="text">
    <h1>Zmittag in<br>Gümligen</h1>
    <p>Alle Tagesmenüs von heute auf einen Blick.</p>
    <div class="keys"><span class="key"><span class="led"></span>Vegi</span><span class="key">Bis 15.–</span><span class="key">Karte</span></div>
  </div>
  <img src="{FINO}">
</body></html>"""

with sync_playwright() as p:
    b = p.chromium.launch()
    page = b.new_page(viewport={"width": 1200, "height": 630})
    page.set_content(HTML, wait_until="networkidle")
    page.evaluate("document.fonts.ready")
    page.screenshot(path=str(OUT))
    b.close()
print(f"wrote {OUT.relative_to(ROOT)}")
