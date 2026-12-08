"""Local web application. Run python app.py and open the printed URL."""
import json
from datetime import date
from functools import lru_cache
from time import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from competitions import COMPETITIONS
from upcoming import forecast
from match_history import recent
from gameweeks import gameweeks
from match_details import details, primary
from match_media import media


@lru_cache(maxsize=128)
def match_report(path, league, day, home, away, refresh):
    if path == "/api/media":
        return media(day, home, away)
    if path == "/api/match/primary":
        return primary(league, day, home, away, refresh)
    return details(league, day, home, away, refresh)


@lru_cache(maxsize=96)
def weeks(league, season, week, refresh):
    return gameweeks(league, season, week)


class Handler(BaseHTTPRequestHandler):
    def send_body(self, status, content_type, body, *, revalidate=False):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        if revalidate:
            self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        url = urlsplit(self.path)
        assets = {"/scoreboard.css": "text/css", "/score-ui.js": "text/javascript", "/gameweeks-client.js": "text/javascript", "/ML-Monogram.svg": "image/svg+xml"}
        if url.path in assets:
            self.send_body(200, assets[url.path], Path(__file__).with_name(url.path[1:]).read_bytes(),
                           revalidate=True)
            return
        params = parse_qs(url.query)
        pages = {
            "/index.html": "index.html", "/landing.html": "index.html",
            "/match": "match.html", "/match.html": "match.html",
            "/match-centre": "match-centre.html", "/match-centre.html": "match-centre.html",
            "/past-games": "match-centre.html",
        }
        if url.path == "/":
            has_round = any(key in params for key in ("league", "season", "week"))
            pages["/"] = "match-centre.html" if has_round else "index.html"
        if url.path in pages:
            page = Path(__file__).with_name(pages[url.path])
            self.send_body(200, "text/html; charset=utf-8", page.read_bytes())
            return
        if url.path not in {"/api/forecasts", "/api/history", "/api/gameweeks", "/api/match", "/api/match/primary", "/api/media"}:
            self.send_error(404)
            return
        league = params.get("league", ["La Liga"])[0]
        limit = params.get("matchweeks", ["1"])[0]
        if league not in COMPETITIONS or not (limit.isascii() and limit.isdigit() and len(limit) <= 2 and 1 <= int(limit) <= 6):
            self.send_error(400)
            return
        try:
            if url.path in {"/api/match", "/api/match/primary", "/api/media"}:
                day, home, away = [params.get(k, [""])[0] for k in ("date", "home", "away")]
                try:
                    valid = date.fromisoformat(day).isoformat() == day
                except ValueError:
                    valid = False
                if not valid or not all(0 < len(t.strip()) <= 160 for t in (home, away)):
                    self.send_error(400)
                    return
                report = match_report(url.path, league, day, home, away, int(time() // 300))
            elif url.path == "/api/gameweeks":
                report = weeks(league, params.get("season",[None])[0], params.get("week",[None])[0], int(time() // 300))
            elif url.path == "/api/history":
                report = recent(league, week=params.get("week", [None])[0],
                                catalog=params.get("view") == ["weeks"])
            else:
                report = forecast(league, int(limit))
        except (OSError, ValueError, KeyError) as exc:
            self.log_error("Forecast unavailable: %s", exc)
            self.send_body(503, "application/json", b'{"error":"Fixture feed unavailable. Please retry."}')
            return
        self.send_body(200, "application/json", json.dumps(report).encode())


if __name__ == "__main__":
    print("Open http://127.0.0.1:8000 in your browser.", flush=True)
    ThreadingHTTPServer(("127.0.0.1", 8000), Handler).serve_forever()
