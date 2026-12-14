"""Read Telegram's public t.me/s previews without login, cookies or API credentials."""
from __future__ import annotations
import re, time
from datetime import datetime, timezone
from urllib.parse import urlparse
import requests
from bs4 import BeautifulSoup

CHANNELS = {
    "Alpha X100 Callers": "AlphaX100Callers",
    "THE DEFI INVESTOR": "the_defi_investor",
    "Memes Don't Lies": "MemesDontLies",
    "KOL Signal": "kolsignal",
}
BASE58_RE = re.compile(r"(?<![1-9A-HJ-NP-Za-km-z])[1-9A-HJ-NP-Za-km-z]{32,44}(?![1-9A-HJ-NP-Za-km-z])")
TICKER_RE = re.compile(r"\$([A-Za-z][A-Za-z0-9]{1,14})")
MC_RE = re.compile(r"(?:MC|MCap|Market\s*Cap)\s*[:=]?\s*\$?([0-9,.]+\s*[KMB]?)", re.I)
LIQ_RE = re.compile(r"(?:Liq|Liquidity)\s*[:=]?\s*\$?([0-9,.]+\s*[KMB]?)", re.I)
VOL_RE = re.compile(r"(?:Vol|Volume)\s*[:=]?\s*\$?([0-9,.]+\s*[KMB]?)", re.I)
HOLDERS_RE = re.compile(r"Holders?\s*[:=]?\s*([0-9,]+)", re.I)
TOP10_RE = re.compile(r"Top\s*10\s*[:=]?\s*([0-9,.]+)\s*%?", re.I)

SESSION = requests.Session()
SESSION.headers.update({
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
})


def _money(raw):
    if not raw: return None
    s = raw.upper().replace(',', '').replace('$', '').strip()
    mult = 1
    if s.endswith('K'): mult, s = 1_000, s[:-1]
    elif s.endswith('M'): mult, s = 1_000_000, s[:-1]
    elif s.endswith('B'): mult, s = 1_000_000_000, s[:-1]
    try: return float(s.strip()) * mult
    except ValueError: return None


def parse_message_text(text):
    mint_match = BASE58_RE.search(text or '')
    ticker_match = TICKER_RE.search(text or '')
    mc_match = MC_RE.search(text or '')
    liq_match = LIQ_RE.search(text or '')
    vol_match = VOL_RE.search(text or '')
    holders_match = HOLDERS_RE.search(text or '')
    top10_match = TOP10_RE.search(text or '')
    return {
        "mint": mint_match.group(0) if mint_match else None,
        "symbol": ticker_match.group(1).upper() if ticker_match else None,
        "reported_mcap": _money(mc_match.group(1)) if mc_match else None,
        "reported_liquidity": _money(liq_match.group(1)) if liq_match else None,
        "reported_volume": _money(vol_match.group(1)) if vol_match else None,
        "reported_holders": int(holders_match.group(1).replace(",", "")) if holders_match else None,
        "reported_top10_pct": float(top10_match.group(1).replace(",", "")) if top10_match else None,
    }


def fetch_channel(username):
    url = f"https://t.me/s/{username}"
    checked = datetime.now(timezone.utc).isoformat()
    try:
        response = SESSION.get(url, timeout=18, allow_redirects=True)
        if response.status_code == 429:
            return {"username": username, "status": "rate_limited", "error": "HTTP 429", "checked": checked, "posts": []}
        response.raise_for_status()
        final_path = urlparse(response.url).path.rstrip('/')
        if final_path == f"/{username}" and "/s/" not in urlparse(response.url).path:
            # Telegram may redirect to the landing card when no public preview is exposed.
            soup = BeautifulSoup(response.text, "html.parser")
            if not soup.select_one(".tgme_widget_message_wrap"):
                return {"username": username, "status": "preview_unavailable", "error": "Telegram redirigió a la ficha del canal; no mostró el feed público.", "checked": checked, "posts": []}
        soup = BeautifulSoup(response.text, "html.parser")
        wraps = soup.select(".tgme_widget_message_wrap")
        if not wraps:
            return {"username": username, "status": "no_public_posts", "error": "La vista pública no contiene publicaciones parseables.", "checked": checked, "posts": []}
        posts = []
        for wrap in wraps:
            msg = wrap.select_one(".tgme_widget_message")
            if not msg: continue
            data_post = msg.get("data-post", "")
            post_id = data_post.rsplit('/', 1)[-1] if data_post else None
            # Telegram may render ordinary text and media captions with different classes.
            text_el = wrap.select_one(".tgme_widget_message_text, .tgme_widget_message_caption")
            text = text_el.get_text(" ", strip=True) if text_el else ""
            # Some callers put the contract behind a clickable link instead of printing it.
            hrefs = [a.get("href", "") for a in wrap.select("a[href]")]
            searchable = " ".join([text, *hrefs])
            time_el = wrap.select_one(".tgme_widget_message_date time")
            posted_at = time_el.get("datetime") if time_el else None
            link_el = wrap.select_one(".tgme_widget_message_date")
            post_url = link_el.get("href") if link_el else (f"https://t.me/{username}/{post_id}" if post_id else url)
            parsed = parse_message_text(searchable)
            # Only contract-bearing posts are stored, including contracts found in link URLs.
            if not post_id or not parsed.get("mint"): continue
            posts.append({
                "post_id": str(post_id), "posted_at": posted_at,
                "text": (text or searchable)[:6000],
                "url": post_url, **parsed,
            })
        return {"username": username, "status": "ok", "error": None, "checked": checked, "posts": posts}
    except requests.RequestException as exc:
        return {"username": username, "status": "network_error", "error": str(exc)[:300], "checked": checked, "posts": []}


def fetch_all():
    results = []
    for label, username in CHANNELS.items():
        results.append({"label": label, **fetch_channel(username)})
        time.sleep(1.0)  # polite spacing between public page requests
    return results
