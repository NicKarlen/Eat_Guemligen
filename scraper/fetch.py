"""Step 1: fetch raw menu content for every restaurant with a source.

Writes one text file per restaurant to scraper/work/<id>.txt and a manifest
(scraper/work/manifest.json) describing what was fetched or why it failed.
No AI involved here: this step is deterministic, so failures are easy to debug.
"""
from __future__ import annotations

import re
from io import BytesIO
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup, Comment

from common import MANIFEST_FILE, WORK_DIR, load_restaurants, log, now, write_json

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/140.0 Safari/537.36",
    "Accept-Language": "de-CH,de;q=0.9",
}
KEEP_ATTRS = {"class", "aria-selected", "aria-current", "selected", "value", "datetime"}
MAX_CHARS = 120_000  # hard cap per restaurant so a broken page can't blow up the prompt


# --------------------------------------------------------------------------- HTML

class Browser:
    """Lazily started Playwright Chromium, shared across restaurants."""

    def __init__(self):
        self._pw = None
        self._browser = None

    def page_html(self, url: str) -> str:
        if self._browser is None:
            from playwright.sync_api import sync_playwright

            self._pw = sync_playwright().start()
            self._browser = self._pw.chromium.launch(headless=True)
        page = self._browser.new_page(viewport={"width": 1440, "height": 1000}, locale="de-CH",
                                      timezone_id="Europe/Zurich")
        try:
            page.goto(url, wait_until="load", timeout=45_000)
            page.wait_for_timeout(5_000)  # JS apps (SV, Coop) fetch menus after load
            page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
            page.wait_for_timeout(1_500)
            try:
                page.wait_for_load_state("networkidle", timeout=6_000)
            except Exception:
                pass
            return page.content()
        finally:
            page.close()

    def close(self):
        try:
            if self._browser:
                self._browser.close()
            if self._pw:
                self._pw.stop()
        except Exception as e:  # never fail the run on cleanup
            log.warning("browser cleanup failed: %s", e)


def _strip_noise(root) -> None:
    for tag in root.find_all(["script", "style", "noscript", "svg", "link", "meta", "iframe",
                              "video", "source", "input", "select", "textarea"]):
        tag.decompose()
    for c in root.find_all(string=lambda s: isinstance(s, Comment)):
        c.extract()
    # Images often carry the only dietary info ("vegan", "vegetarisch") in their alt text.
    for img in root.find_all("img"):
        alt = (img.get("alt") or img.get("title") or "").strip()
        img.replace_with(f" [{alt}] " if alt else "")
    # Sites like SV render dish titles as <button>; keep the text, drop the element.
    for tag in root.find_all(["button", "picture", "form", "label"]):
        tag.unwrap()


def reduce_sv(soup: BeautifulSoup):
    """SV Restaurant (Angular): keep the weekday tabs (active one marks today) and the menu card."""
    body = soup.body or soup
    tabs = body.find("nav", class_=lambda c: c and "tab-nav-bar" in c)
    card = body.find(lambda t: t.name == "mat-card" and "menu-container" in (t.get("class") or []))
    if not card:
        return None
    wrapper = soup.new_tag("div")
    if tabs:
        wrapper.append(tabs)
    wrapper.append(card)
    return wrapper


def reduce_coop(soup: BeautifulSoup):
    body = soup.body or soup
    wrap = body.find("div", class_="menues__wrapper") or body.find("div", {"data-init": "restaurant-menues"})
    return wrap


def reduce_mattenhof(soup: BeautifulSoup):
    body = soup.body or soup
    for row in body.find_all("div", class_="et_pb_row"):
        if row.get_text(strip=True).startswith("Tagesmenü"):
            wrapper = soup.new_tag("div")
            prev = row.find_previous_sibling("div", class_="et_pb_row")
            if prev and prev.find("h2"):  # the date heading sits in the row before
                wrapper.append(prev)
            wrapper.append(row)
            return wrapper
    return None


REDUCERS = {"sv": reduce_sv, "coop": reduce_coop, "mattenhof": reduce_mattenhof}


def simplify_html(node) -> str:
    """Make HTML compact for the model: drop noise and most attributes, collapse whitespace."""
    _strip_noise(node)
    for tag in node.find_all(True):
        tag.attrs = {k: v for k, v in tag.attrs.items() if k in KEEP_ATTRS}
        if "class" in tag.attrs:  # framework classes are noise; keep only state markers
            cls = [c for c in tag["class"] if re.search(r"active|selected|current|today", c, re.I)]
            if cls:
                tag["class"] = cls
            else:
                del tag.attrs["class"]
    html = str(node)
    html = re.sub(r"\s+", " ", html)
    html = re.sub(r">\s+<", "><", html)
    # drop empty wrappers like <div></div>
    for _ in range(3):
        html = re.sub(r"<(div|span|section|p)>\s*</\1>", "", html)
    return html


def fetch_html(browser: Browser, source: dict) -> tuple[str, list[str]]:
    url = source["url"]
    soup = BeautifulSoup(browser.page_html(url), "html.parser")
    reducer = REDUCERS.get(source.get("reducer") or "")
    node = reducer(soup) if reducer else None
    if reducer and node is None:
        log.warning("  reducer '%s' found nothing, falling back to full body", source["reducer"])
    return simplify_html(node or soup.body or soup), [url]


# --------------------------------------------------------------------------- PDF

def pdf_links_by_keyword(page_url: str, keyword: str) -> list[str]:
    r = requests.get(page_url, headers=HEADERS, timeout=20)
    r.raise_for_status()
    soup = BeautifulSoup(r.text, "html.parser")
    links = []
    for a in soup.find_all("a", href=re.compile(r"\.pdf", re.I)):
        # match link text and the PDF's file name, not the folder path (folders are often
        # named after the menu section and would match every PDF in it)
        filename = a["href"].split("#")[0].split("?")[0].rsplit("/", 1)[-1]
        text = f"{a.get_text(' ', strip=True)} {a.get('title') or ''} {filename}"
        if re.search(keyword, text, re.I):
            url = urljoin(page_url, a["href"].split("#")[0])
            if url not in links:
                links.append(url)
    return links


def pdf_links_by_redirect(urls: list[str]) -> list[str]:
    links = []
    for url in urls:
        try:
            r = requests.get(url, headers=HEADERS, timeout=20, allow_redirects=True, stream=True)
            final = r.url.split("#")[0]
            is_pdf = final.lower().split("?")[0].endswith(".pdf") or "pdf" in r.headers.get("Content-Type", "")
            r.close()
            if is_pdf and final not in links:
                links.append(final)
        except requests.RequestException as e:
            log.warning("  redirect check failed for %s: %s", url, e)
    return links


def pdf_text(url: str) -> str:
    from pypdf import PdfReader

    r = requests.get(url, headers=HEADERS, timeout=30)
    r.raise_for_status()
    reader = PdfReader(BytesIO(r.content))
    pages = [f"--- Seite {i + 1} ---\n{(p.extract_text() or '').strip()}" for i, p in enumerate(reader.pages)]
    return "\n".join(pages)


def fetch_pdf(source: dict) -> tuple[str, list[str]]:
    if source.get("strategy") == "keyword":
        urls = pdf_links_by_keyword(source["page"], source["keyword"])
    elif source.get("strategy") == "redirect":
        urls = pdf_links_by_redirect(source["urls"])
    else:
        raise ValueError(f"unknown pdf strategy: {source.get('strategy')}")
    if not urls:
        raise RuntimeError("no PDF link found")
    parts = [f"========== PDF {i}/{len(urls)}: {u} ==========\n{pdf_text(u)}" for i, u in enumerate(urls, 1)]
    return "\n\n".join(parts), urls


# --------------------------------------------------------------------------- main

def run(only: set[str] | None = None) -> dict:
    WORK_DIR.mkdir(parents=True, exist_ok=True)
    for old in WORK_DIR.glob("*.txt"):
        old.unlink()
    manifest = {"fetched_at": now().isoformat(timespec="seconds"), "restaurants": {}}
    browser = Browser()
    try:
        for r in load_restaurants():
            source = r.get("source") or {"type": "none"}
            if source["type"] == "none" or (only and r["id"] not in only):
                continue
            log.info("fetch %-16s (%s)", r["id"], source["type"])
            entry = {"name": r["name"], "type": source["type"], "hints": r.get("hints", "")}
            try:
                if source["type"] == "html":
                    content, urls = fetch_html(browser, source)
                elif source["type"] == "pdf":
                    content, urls = fetch_pdf(source)
                else:
                    raise ValueError(f"unknown source type {source['type']}")
                if len(content.strip()) < 80:
                    raise RuntimeError(f"content suspiciously short ({len(content.strip())} chars)")
                content = content[:MAX_CHARS]
                (WORK_DIR / f"{r['id']}.txt").write_text(content, encoding="utf-8")
                entry.update(status="ok", source_urls=urls, chars=len(content))
                log.info("  ok, %d chars from %s", len(content), ", ".join(urls))
            except Exception as e:
                entry.update(status="fetch_failed", error=f"{type(e).__name__}: {e}"[:500])
                log.error("  FAILED: %s", entry["error"])
            manifest["restaurants"][r["id"]] = entry
    finally:
        browser.close()
    write_json(MANIFEST_FILE, manifest)
    return manifest


if __name__ == "__main__":
    from common import setup_logging

    setup_logging()
    run()
