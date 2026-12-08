"""Convert ESPN soccer scoreboards into fixtures and regulation-time results."""
import csv
import gzip
import io
import json
import re
import unicodedata
from datetime import date, timedelta
from functools import lru_cache
from time import time
from urllib.request import Request, urlopen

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
            status = game.get("status") or event.get("status", {})
            kind = status.get("type", {}).get("name")
            match = dict(date=(game.get("date") or event["date"])[:10], team1=teams[0], team2=teams[1])
            match["crests"] = {side: row["team"]["logo"] for side, row in sides.items() if row["team"].get("logo")}
            if game.get("timeValid", True) and kind != "STATUS_TIME_TBD":
                match["kickoff"] = game.get("date") or event["date"]
            match["stadium"] = (game.get("venue") or {}).get("fullName")
            week = event.get("week") or {}
            if week.get("number"):
                match["round"] = f"Matchweek {week['number']}"
            elif isinstance(game.get("series"), dict) and game["series"].get("title"):
                match["round"] = game["series"]["title"]
            slug = (event.get("season") or {}).get("slug", "")
            if slug:
                match["phase"] = slug
            if not match.get("round") and slug and slug not in {"regular-season", "league-phase", "group-stage"}:
                match["round"] = slug.replace("-", " ").title()
            if kind in {"STATUS_SCHEDULED", "STATUS_TIME_TBD"}:
                matches.append(match)
            elif status.get("type", {}).get("completed") or kind in {"STATUS_FINAL", "STATUS_FULL_TIME"}:
                scores = [str(sides[k].get("score", "")) for k in ("home", "away")]
                if all(s.isdecimal() for s in scores):
                    match["final_score"] = list(map(int, scores))
                    if status.get("period") == 2:
                        match["score"] = match["final_score"]
                    penalties = [str(sides[k].get("shootoutScore", "")) for k in ("home", "away")]
                    if all(s.isdecimal() for s in penalties):
                        match["shootout"] = list(map(int, penalties))
                    matches.append(match)
    return matches


CLUB_ARCHIVES = {
    "UEFA Champions League": "UEFA_1_champions-league",
    "UEFA Europa League": "UEFA_1_europa-league",
    "UEFA Conference League": "UEFA_1_conference-league",
    "Carabao Cup": "ENG_CUP_efl-cup", "FA Cup": "ENG_CUP_fa-cup",
    "Copa del Rey": "ESP_CUP_copa-del-rey", "Coppa Italia": "ITA_CUP_coppa-italia",
}
NATIONAL = {"AFCON", "UEFA EURO", "FIFA World Cup", "UEFA Nations League"}


@lru_cache(maxsize=128)
def scoreboard_year(competition, year, refresh):
    url = (f"https://site.api.espn.com/apis/site/v2/sports/soccer/{CUP_CODES[competition]}/scoreboard"
           f"?dates={year}&limit=1000")
    req = Request(url, headers={"Accept": "application/json", "User-Agent": "Games-predictor/1.0"})
    with urlopen(req, timeout=12) as response:
        raw = response.read()
        return scoreboard_matches(json.loads(gzip.decompress(raw) if raw.startswith(b"\x1f\x8b") else raw))


def read_scoreboard(competition, start, stop):
    first, last = start.isoformat(), stop.isoformat()
    matches = []
    for year in range(start.year, stop.year + 1):
        refresh = int(time() // 900) if year >= date.today().year else 0
        matches.extend(m for m in scoreboard_year(competition, year, refresh)
                       if first <= m["date"] <= last)
    return matches

def archive_fixtures(competition, today):
    year = today.year - int(today.month < 7)
    code = f"{year % 100:02}{(year + 1) % 100:02}"
    folder = CLUB_ARCHIVES[competition]
    url = f"https://raw.githubusercontent.com/oladeeayo/open-matchday/master/data/{folder}/fixtures_{code}.csv"
    with urlopen(url, timeout=10) as response:
        rows = csv.DictReader(io.StringIO(response.read().decode("utf-8-sig")))
        return [dict(date=r["date"], team1=r["home"], team2=r["away"], round="Matchweek "+r["gw"] if r.get("gw") else "") for r in rows
                if r["date"] > today.isoformat() and all(
                    v.strip() and not re.search(r"\b(TBD|TBA|winner|loser)\b", v, re.I)
                    for v in (r["home"], r["away"]))]


def round_label(match):
    if match.get("round"):
        return str(match["round"])
    day = date.fromisoformat(match["date"])
    monday = day - timedelta(days=day.weekday())
    return f"Week of {monday.isoformat()}"


def fetch_cup(competition, today, end, limit=1):
    # A finals tournament may be years away. Search successive disjoint
    # intervals, stopping as soon as enough named pairings have been found.
    start = today + timedelta(days=1)
    matches = []
    try:
        for span in (45, 180, 365, 1000):
            stop = min(end, start + timedelta(days=span-1))
            if start > stop:
                break
            matches.extend(read_scoreboard(competition, start, stop))
            count = len({round_label(m) for m in matches
                         if m["date"] > today.isoformat() and "score" not in m})
            if count > limit:
                break
            start = stop + timedelta(days=1)
    except (OSError, ValueError, KeyError):
        pass  # A recent-results request may still succeed.
    if not matches and competition in CLUB_ARCHIVES:
        try:
            matches = archive_fixtures(competition, today)
        except (OSError, ValueError, KeyError):
            pass
    try:
        matches.extend(read_scoreboard(competition, today-timedelta(days=90), today))
    except (OSError, ValueError, KeyError):
        if not matches:
            raise
    return matches
