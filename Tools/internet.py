"""HTTPS only. Resolve once and pin the connection to a public IP."""

import ipaddress
import json
import math
import re
import socket
import time
from concurrent.futures import Future
from contextvars import ContextVar
from functools import lru_cache
from threading import BoundedSemaphore, Thread
from urllib.parse import quote, urlencode, urlsplit

import urllib3

from .extensions import expose

sources = ContextVar("source_cards", default=None)


@lru_cache(maxsize=12)
def _fetch(url, bucket):
    u = urlsplit(url)
    if not u.hostname or not url.startswith("https://") or not url.isprintable():
        raise ValueError("Invalid HTTPS URL")
    if u.scheme != "https" or u.port not in (443, None) or u.username is not None:
        raise ValueError("Public HTTPS required")
    host = u.hostname.encode("idna").decode()
    if not re.fullmatch(r"[a-zA-Z0-9.-]+", host):
        raise ValueError("Invalid host")
    ip = ipaddress.ip_address(socket.getaddrinfo(host, 443, socket.AF_INET)[0][4][0])
    if not ip.is_global or ip.is_multicast:
        raise ValueError("Public hosts only")
    with urllib3.HTTPSConnectionPool(
        str(ip), server_hostname=host, assert_hostname=host, cert_reqs="CERT_REQUIRED"
    ) as pool:
        r = pool.urlopen(
            "GET",
            (u.path or "/") + ("?" + u.query if u.query else ""),
            headers={
                "Host": host,
                "User-Agent": "SEVEN/1.0",
                "Accept-Encoding": "identity",
            },
            redirect=False,
            retries=False,
            timeout=6,
            preload_content=False,
        )
        try:
            if r.status != 200:
                raise ValueError(f"Provider returned HTTP {r.status}")
            if r.headers.get("Content-Encoding", "identity") != "identity":
                raise ValueError("Unsupported response encoding")
            return r.read(1000000, decode_content=False)
        finally:
            r.close()


def _get(url, **params):
    url += "?" + urlencode(params) if params else ""
    from ToolCalling.execution import current

    ctx = current.get()
    deadline = ctx.deadline if ctx else time.monotonic() + 12
    return _bounded(lambda: _fetch(url, int(time.time() // 120)), deadline)


def _result(url, data, *, provider=False, result_link=None):
    if not data:
        from ToolCalling.tool_result import failure

        return failure("NO_RESULTS", "No matching results")
    cards = sources.get()
    if cards is not None:
        if provider:
            # Identity is local to this turn. Never copy search terms to provider URLs.
            link = url
            if (
                result_link
                and result_link.startswith("https://")
                and result_link.isprintable()
            ):
                parsed = urlsplit(result_link)
                if (
                    parsed.hostname
                    and parsed.username is None
                    and chr(92) not in result_link
                ):
                    link = result_link
            cards.append(
                {
                    "id": len(cards) + 1,
                    "url": link,
                    "provider": urlsplit(url).hostname,
                    "kind": "Provider" if link == url else "Result",
                }
            )
        elif url not in cards:
            cards.append(url)
    return {"source": url, "untrusted_external_data": data}


def _number(value):
    return type(value) in (float, int) and math.isfinite(value)


def _missing():
    from ToolCalling.tool_result import failure

    return failure("UNAVAILABLE", "Provider omitted requested data")


@expose("search|web|internet|online|खोज")
def web_search(query: str):
    """Send query to DuckDuckGo for public web results."""
    from bs4 import BeautifulSoup
    from ToolCalling.tool_result import failure

    for url in ("https://lite.duckduckgo.com/lite/", "https://html.duckduckgo.com/html/"):
        try:
            soup = BeautifulSoup(_get(url, q=query), "html.parser")
        except (ValueError, OSError, urllib3.exceptions.HTTPError):
            continue
        links = _search_links(soup)
        if links:
            return _result(url, links, provider=True, result_link=links[0]["url"])
        if soup.select_one(".no-results, .no-results__message"):
            return failure("NO_RESULTS", "Search returned no accessible results.")
    return failure("UNAVAILABLE", "DuckDuckGo returned no usable search page. Try later.", retryable=True)


def _search_links(soup):
    from urllib.parse import parse_qs

    links = []
    for anchor in soup.select("a.result__a[href], a.result-link[href]"):
        if anchor.find_parent(class_=["result-sponsored", "result--ad"]):
            continue
        href = anchor["href"]
        link = parse_qs(urlsplit(href).query).get("uddg", [href])[0]
        if not link.startswith("https://") or not link.isprintable() or len(link) > 400:
            continue
        container = anchor.find_parent(class_="result")
        snippet = container.select_one(".result__snippet") if container else None
        row = anchor.find_parent("tr")
        if row and (following := row.find_next_sibling("tr")):
            snippet = following.select_one(".result-snippet") or snippet
        links.append(
            {
                "title": anchor.get_text(" ", strip=True)[:140],
                "url": link,
                "extract": snippet.get_text(" ", strip=True)[:280] if snippet else "",
            }
        )
        if len(links) == 4:
            break
    return links


@expose("website|webpage|article|https|link")
def read_webpage(url: str):
    """Fetch public HTTPS page text for local summarization. No redirects."""
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(_get(url), "html.parser")
    for node in soup.select("script,style,nav,footer"):
        node.decompose()
    return _result(
        url, (soup.article or soup.body or soup).get_text(" ", strip=True)[:1200]
    )


@expose("weather|forecast|temperature|मौसम")
def get_weather(city: str):
    """Send city to Open-Meteo for current and daily weather."""
    places = json.loads(
        _get("https://geocoding-api.open-meteo.com/v1/search", name=city, count=1)
    ).get("results")
    if not places:
        from ToolCalling.tool_result import failure

        return failure("NO_RESULTS", "Location not found")
    place = places[0]
    if not all(_number(place.get(k)) for k in ("latitude", "longitude")):
        return _missing()
    url = "https://api.open-meteo.com/v1/forecast"
    forecast = json.loads(
        _get(
            url,
            latitude=place["latitude"],
            longitude=place["longitude"],
            current="temperature_2m,wind_speed_10m",
            daily="temperature_2m_max,precipitation_probability_max",
            timezone="auto",
            forecast_days=3,
        )
    )
    if not _number((forecast.get("current") or {}).get("temperature_2m")):
        return _missing()
    forecast["location"] = [place.get("name", city), place.get("country")]
    return _result(url, forecast, provider=True)


@expose("news|headlines|समाचार")
def get_news(query: str = "world"):
    """Send topic to Google News for English headlines (India edition)."""
    from xml.etree.ElementTree import ParseError

    from defusedxml.common import DefusedXmlException
    from defusedxml.ElementTree import fromstring

    from ToolCalling.tool_result import failure

    # Without an edition Google redirects to a localized feed. Keep redirects
    # disabled and address the final RSS endpoint directly.
    url = "https://news.google.com/rss/search"
    try:
        feed = fromstring(_get(url, q=query, hl="en-IN", gl="IN", ceid="IN:en"))
    except (TimeoutError, urllib3.exceptions.TimeoutError):
        return failure("TIMEOUT", "Google News timed out. No headlines were retrieved.")
    except (
        ValueError,
        OSError,
        urllib3.exceptions.HTTPError,
        ParseError,
        DefusedXmlException,
    ):
        return failure(
            "UNAVAILABLE", "Google News was unavailable. No headlines were retrieved."
        )
    articles = []
    cards = sources.get()
    for item in feed.findall("./channel/item"):
        title = " ".join((item.findtext("title") or "").split())
        link = item.findtext("link") or ""
        if (
            not title
            or not link.startswith("https://news.google.com/rss/articles/")
            or not link.isprintable()
        ):
            continue
        # Google article URLs can individually exceed the tool result budget.
        # Keep full links in the UI and only concise evidence in model context.
        articles.append(
            {"title": title[:240], "published": (item.findtext("pubDate") or "")[:48]}
        )
        if cards is not None:
            cards.append(
                {
                    "id": len(cards) + 1,
                    "url": link,
                    "kind": "Headline",
                    "provider": "news.google.com",
                }
            )
        if len(articles) == 3:
            break
    if not articles:
        return failure("NO_RESULTS", "Google News returned no matching headlines.")
    return {"source": url, "untrusted_external_data": articles}


@expose("youtube|videos|video")
def search_youtube(query: str):
    """Search public YouTube pages via DuckDuckGo."""
    return web_search("site:youtube.com/watch " + query)


# Socket timeouts alone cannot bound DNS or a response that trickles bytes.
# Limit stalled workers across turns and never let late data publish a card.
_slots = BoundedSemaphore(3)


def _bounded(fetch, deadline):
    if not _slots.acquire(blocking=False):
        raise TimeoutError
    result = Future()

    def work():
        try:
            result.set_result(fetch())
        except Exception as exc:  # noqa: BLE001 - transfer provider errors to the caller
            result.set_exception(exc)
        finally:
            _slots.release()

    Thread(target=work, daemon=True).start()
    return result.result(timeout=max(0, deadline - time.monotonic()))


@expose("transcript|youtube|captions")
def get_youtube_transcript(video_id: str, offset: int = 0):
    """Request English or Hindi captions from YouTube by 11-character video ID."""
    from youtube_transcript_api import YouTubeTranscriptApi

    if not re.fullmatch("[A-Za-z0-9_-]{11}", video_id):
        raise ValueError("Invalid ID")
    import requests

    from ToolCalling.execution import current

    deadline = min(
        time.monotonic() + 12, current.get().deadline if current.get() else float("inf")
    )

    class CaptionSession(requests.Session):
        def request(self, *args, **kwargs):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError
            kwargs["timeout"] = (min(3, remaining / 2), min(5, remaining / 2))
            return super().request(*args, **kwargs)

    def fetch():
        with CaptionSession() as client:
            return YouTubeTranscriptApi(http_client=client).fetch(
                video_id, languages=["en", "hi"]
            )

    rows = _bounded(fetch, deadline)
    return _result(
        "https://www.youtube.com/watch?v=" + video_id,
        " ".join(r.text for r in rows)[offset : offset + 1200],
    )


@expose("crypto|bitcoin|ethereum")
def get_crypto_price(coin: str):
    """Send CoinGecko ID to CoinGecko for USD and INR quotes."""
    url = "https://api.coingecko.com/api/v3/simple/price"
    prices = json.loads(_get(url, ids=coin, vs_currencies="usd,inr"))
    if not all(_number(prices.get(coin, {}).get(k)) for k in ("usd", "inr")):
        return _missing()
    return _result(url, prices, provider=True)


@expose("stock|shares|ticker")
def get_stock_price(symbol: str):
    """Request latest available quote from Yahoo Finance, possibly delayed."""
    url = "https://query1.finance.yahoo.com/v8/finance/chart/" + quote(symbol, safe="")
    m = json.loads(_get(url))["chart"]["result"][0]["meta"]
    if (
        not _number(m.get("regularMarketPrice"))
        or not _number(m.get("regularMarketTime"))
        or not m.get("currency")
        or not m.get("symbol")
    ):
        return _missing()
    return _result(
        url,
        {
            k: m[k]
            for k in ("symbol", "currency", "regularMarketPrice", "regularMarketTime")
        },
    )


@expose("currency|exchange|usd|inr|rupees|dollars")
def convert_currency(amount: float, base: str, target: str):
    """Get reference exchange rates from Frankfurter using currency codes."""
    url = "https://api.frankfurter.dev/v1/latest"
    data = json.loads(_get(url, base=base.upper(), symbols=target.upper()))
    rate = data.get("rates", {}).get(target.upper())
    if not _number(rate) or not data.get("date"):
        return _missing()
    return _result(url, [data["date"], amount * rate, target], provider=True)


@expose("holidays|holiday")
def get_public_holidays(country: str, year: int):
    """Query Nager.Date for public holidays by two-letter country code."""
    if not re.fullmatch("[a-zA-Z]{2}", country):
        raise ValueError("Invalid country")
    url = f"https://date.nager.at/api/v3/PublicHolidays/{year}/{country.upper()}"
    return _result(url, [(r["date"], r["name"]) for r in json.loads(_get(url))])
