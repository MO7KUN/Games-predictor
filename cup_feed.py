"""Convert ESPN soccer scoreboards into fixtures and regulation-time results."""
import json
import re
import unicodedata
from datetime import timedelta
from urllib.request import urlopen

from competitions import CUP_CODES


def team_key(name):
    name = re.sub(r"\s*\([A-Z]{3}\)$", "", name)
    name = unicodedata.normalize("NFKD", name.casefold())
    name = "".join(c for c in name if not unicodedata.combining(c))
    name = re.sub(r"\b(fc|afc|cf)\b", "", name)
    return " ".join(re.findall(r"[a-z0-9]+", name))


def scoreboard_matches(payload):
    matches = []
    for event in payload["events"]:
        for game in event.get("competitions", []):
            sides = {c["homeAway"]: c for c in game["competitors"]}
            if set(sides) != {"home", "away"}:
                continue
            teams = [sides[k]["team"].get("displayName", "") for k in ("home", "away")]
            if any(not t or re.search(r"\b(TBD|TBA|winner of|loser of)\b", t, re.I) for t in teams):
                continue
            status = game.get("status") or event["status"]
            kind = status["type"]["name"]
            match = dict(date=game["date"][:10], team1=teams[0], team2=teams[1])
            if kind == "STATUS_SCHEDULED":
                matches.append(match)
            elif kind in {"STATUS_FINAL", "STATUS_FULL_TIME"} and status.get("period") == 2:
                scores = [str(sides[k].get("score", "")) for k in ("home", "away")]
                if all(s.isdecimal() for s in scores):
                    match["score"] = list(map(int, scores))
                    matches.append(match)
    return matches


def fetch_cup(competition, today, end):
    # Keep responses below the scoreboard's event limit, including early cup rounds.
    start = today - timedelta(days=90)
    matches = []
    while start <= end:
        stop = min(start + timedelta(days=13), end)
        url = (f"https://site.api.espn.com/apis/site/v2/sports/soccer/{CUP_CODES[competition]}/scoreboard"
               f"?dates={start:%Y%m%d}-{stop:%Y%m%d}&limit=1000")
        with urlopen(url, timeout=15) as response:
            matches.extend(scoreboard_matches(json.load(response)))
        start = stop + timedelta(days=1)
    return matches
