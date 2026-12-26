"""Shared fetcher for the ggendb parsers.

Modes (env GGENDB_MODE):
  auto     - try requests first; if the site answers browser_required,
             switch to a single reused Playwright browser for the rest
             of the process (default)
  requests - requests only
  browser  - Playwright only

Cookie: env GGENDB_COOKIE (GitHub Actions secret). Never hardcode it.
"""
import os
import sys
from urllib.parse import urlencode

BASE_SITE = "https://ggendb.up.railway.app/"

BROWSER_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "ko-KR,ko;q=0.9,en-US;q=0.8,en;q=0.7,ja;q=0.6",
    "Referer": BASE_SITE,
    "Origin": BASE_SITE.rstrip("/"),
    "Sec-Fetch-Dest": "empty",
    "Sec-Fetch-Mode": "cors",
    "Sec-Fetch-Site": "same-origin",
}


class BlockedError(RuntimeError):
    """Site answered browser_required / bot block. Never treat as data."""


def mode():
    m = os.environ.get("GGENDB_MODE", "auto").strip().lower()
    if "--browser" in sys.argv:
        m = "browser"
    return m if m in ("auto", "requests", "browser") else "auto"


def is_blocked_payload(data):
    if not isinstance(data, dict):
        return False
    err = str(data.get("error") or "").lower()
    msg = str(data.get("message") or "").lower()
    if err == "browser_required":
        return True
    if "browser" in err and ("required" in err or "block" in err):
        return True
    if "open this data through" in msg:
        return True
    return bool(err) and "rows" not in data and "id" not in data and "name" not in data


def cookie():
    return os.environ.get("GGENDB_COOKIE", "").strip()


def new_session():
    import requests
    sess = requests.Session()
    sess.headers.update(BROWSER_HEADERS)
    c = cookie()
    if c:
        sess.headers["Cookie"] = c
    try:
        sess.get(BASE_SITE, timeout=15)
    except Exception as e:
        print(f"[warmup] homepage GET failed (continuing): {e}")
    return sess


class BrowserFetcher:
    """One Playwright browser reused for every request in the process."""

    def __init__(self):
        self._pw = None
        self._browser = None
        self._page = None

    def _ensure(self):
        if self._page is not None:
            return
        try:
            from playwright.sync_api import sync_playwright
        except ImportError as e:
            raise BlockedError(
                "Playwright missing: pip install playwright && playwright install chromium"
            ) from e
        self._pw = sync_playwright().start()
        self._browser = self._pw.chromium.launch(headless=True)
        ctx = self._browser.new_context(
            user_agent=BROWSER_HEADERS["User-Agent"], locale="ko-KR"
        )
        c = cookie()
        if c:
            cookies = []
            for part in c.split(";"):
                if "=" in part:
                    k, v = part.split("=", 1)
                    cookies.append({
                        "name": k.strip(), "value": v.strip(),
                        "domain": "ggendb.up.railway.app", "path": "/",
                    })
            if cookies:
                ctx.add_cookies(cookies)
        self._page = ctx.new_page()
        self._page.goto(BASE_SITE, wait_until="domcontentloaded", timeout=30000)
        self._page.wait_for_timeout(1500)
        print("[browser] Playwright session ready")

    def fetch_json(self, url, params=None):
        self._ensure()
        full = url + ("?" + urlencode(params) if params else "")
        data = self._page.evaluate(
            """async (u) => {
                const r = await fetch(u, {headers: {'Accept': 'application/json'},
                                          credentials: 'include'});
                const t = await r.text();
                try { return {status: r.status, json: JSON.parse(t)}; }
                catch(e) { return {status: r.status, json: null, text: t.slice(0, 500)}; }
            }""",
            full,
        )
        if data.get("status") == 404:
            return None
        if data.get("json") is None:
            raise BlockedError(
                f"[browser] not JSON (HTTP {data.get('status')}): {str(data.get('text'))[:300]}"
            )
        if is_blocked_payload(data["json"]):
            raise BlockedError(f"[browser] still blocked: {data['json']!r}")
        return data["json"]

    def close(self):
        try:
            if self._browser:
                self._browser.close()
            if self._pw:
                self._pw.stop()
        except Exception:
            pass
        self._page = self._browser = self._pw = None


_BROWSER = BrowserFetcher()
_USE_BROWSER = mode() == "browser"


def fetch_json(sess, url, params=None, where=""):
    """Fetch JSON honoring GGENDB_MODE. In auto mode a browser_required
    answer switches this process to the browser and retries once."""
    global _USE_BROWSER
    if _USE_BROWSER:
        return _BROWSER.fetch_json(url, params)
    r = sess.get(url, params=params, headers=BROWSER_HEADERS, timeout=20)
    if r.status_code == 404:
        return None
    ctype = (r.headers.get("Content-Type") or "").lower()
    text = r.text or ""
    blocked = "text/html" in ctype or text.lstrip().startswith(("<!DOCTYPE", "<html"))
    data = None
    if not blocked:
        try:
            data = r.json()
        except Exception:
            blocked = True
    if not blocked and is_blocked_payload(data):
        blocked = True
    if blocked:
        if mode() == "auto":
            print(f"[{where or url}] browser_required -> switching to Playwright")
            _USE_BROWSER = True
            return _BROWSER.fetch_json(url, params)
        raise BlockedError(f"[{where or url}] blocked (HTTP {r.status_code}): {text[:300]!r}")
    r.raise_for_status()
    return data
