"""Local web application. Run python app.py and open the printed URL."""
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from competitions import COMPETITIONS
from upcoming import forecast
from match_history import recent
from gameweeks import gameweeks


class Handler(BaseHTTPRequestHandler):
    def send_body(self, status, content_type, body):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        url = urlsplit(self.path)
        if url.path in {"/", "/past-games"}:
            self.send_body(200, "text/html; charset=utf-8", Path(__file__).with_name("index.html").read_bytes())
            return
        if url.path not in {"/api/forecasts", "/api/history", "/api/gameweeks"}:
            self.send_error(404)
            return
        params = parse_qs(url.query)
        league = params.get("league", ["La Liga"])[0]
        limit = params.get("matchweeks", ["1"])[0]
        if league not in COMPETITIONS or not (limit.isascii() and limit.isdigit() and len(limit) <= 2 and 1 <= int(limit) <= 6):
            self.send_error(400)
            return
        try:
            if url.path == "/api/gameweeks":
                report = gameweeks(league, params.get("season",[None])[0], params.get("week",[None])[0])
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
