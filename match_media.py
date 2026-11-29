"""Match-related coverage within a bounded window around kickoff."""
import gzip
import json
import re
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from cup_feed import team_key


def media(day, home, away):
    day = date.fromisoformat(day)
    start, stop = day - timedelta(days=5), day + timedelta(days=3)
    names = [team_key(name) or name for name in (home, away)]
    terms = " ".join(f'"{name}"' for name in names)
    window = f" after:{start} before:{stop}"
    news_query = urlencode({"q": terms + window, "hl": "en", "gl": "US", "ceid": "US:en"})
    social_query = urlencode({"q": terms, "since": f"{start}T00:00:00Z",
                              "until": f"{stop}T00:00:00Z", "limit": 10, "sort": "top"})

    def read(url):
        request = Request(url, headers={"User-Agent": "Games-predictor/1.0"})
        with urlopen(request, timeout=4) as response:
            body = response.read(1000000)
            return gzip.decompress(body) if body.startswith(b"\x1f\x8b") else body

    def news():
        root = ET.fromstring(read("https://news.google.com/rss/search?" + news_query))
        return [{"title": item.findtext("title"), "url": item.findtext("link")}
                for item in root.findall("./channel/item")[:5]
                if item.findtext("title") and item.findtext("link")]

    def posts():
        data = json.loads(read("https://public.api.bsky.app/xrpc/app.bsky.feed.searchPosts?" + social_query))
        items = []
        for post in data.get("posts", []):
            uri = re.fullmatch(r"at://([\w:.%-]+)/app\.bsky\.feed\.post/([\w.-]+)", post.get("uri", ""))
            record = post.get("record", {})
            if uri and record.get("text") and str(start) <= record.get("createdAt", "")[:10] < str(stop):
                items.append({"title": record["text"], "by": post.get("author", {}).get("handle"),
                              "url": f"https://bsky.app/profile/{uri[1]}/post/{uri[2]}"})
        return items[:5]

    result = {"news_search": "https://news.google.com/search?" + news_query,
              "social_search": "https://bsky.app/search?" + urlencode({"q": terms + f" since:{start} until:{stop}"})}
    with ThreadPoolExecutor(max_workers=2) as pool:
        tasks = {key: pool.submit(fetch) for key, fetch in (("articles", news), ("social", posts))}
        for key, task in tasks.items():
            try:
                result[key] = task.result()
            except (OSError, ValueError, ET.ParseError):
                result[key] = []
                result[key + "_unavailable"] = True
    return result
