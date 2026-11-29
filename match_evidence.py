"""Optional match-sheet, availability and discipline evidence for the match page."""
import csv
import gzip
import io
import json
import os
import re
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from functools import lru_cache
from pathlib import Path
from time import time
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from cup_feed import team_key
from espn_match import identity as espn_team_name

API_LEAGUES = {
    "Premier League": 39, "La Liga": 140, "Serie A": 135, "Bundesliga": 78,
    "Ligue 1": 61, "FA Cup": 45, "Carabao Cup": 48, "Copa del Rey": 143,
    "Coppa Italia": 137, "Coupe de France": 66, "FIFA World Cup": 1,
    "UEFA Champions League": 2, "UEFA Europa League": 3, "UEFA EURO": 4,
    "UEFA Nations League": 5, "AFCON": 6, "UEFA Conference League": 848,
}
DOMESTIC = {"Premier League": "E0", "FA Cup": "E0", "Carabao Cup": "E0",
            "La Liga": "SP1", "Copa del Rey": "SP1", "Serie A": "I1",
            "Coppa Italia": "I1", "Bundesliga": "D1", "Ligue 1": "F1",
            "Coupe de France": "F1"}
ALIASES = {"man united": "manchester united", "man city": "manchester city",
           "tottenham hotspur": "tottenham", "newcastle united": "newcastle",
           "west ham united": "west ham", "brighton and hove albion": "brighton",
           "wolverhampton wanderers": "wolves", "nott m forest": "nottingham forest",
           "ath madrid": "atletico madrid", "club atletico de madrid": "atletico madrid",
           "inter milan": "internazionale", "inter": "internazionale",
           "espanyol barcelona": "espanyol", "rcd espanyol de barcelona": "espanyol",
           "rc celta": "celta vigo", "rc celta de vigo": "celta vigo",
           "real betis balompie": "real betis", "cd alaves": "alaves",
           "paris saint germain": "psg", "bayern munchen": "bayern munich"}
FAILURES = (OSError, ValueError, KeyError, TypeError, IndexError)
SIDES = ("home", "away")


def identity(name):
    key = team_key(name or "")
    return ALIASES.get(key, espn_team_name(name or ""))


def read(url, key=None):
    headers = {"User-Agent": "Games-predictor/1.0"}
    if key:
        headers["x-apisports-key"] = key
    with urlopen(Request(url, headers=headers), timeout=8) as response:
        body = response.read()
        return gzip.decompress(body) if body.startswith(b"\x1f\x8b") else body


@lru_cache(maxsize=256)
def api_rows(endpoint, query, bucket):
    key = os.environ.get("API_FOOTBALL_KEY")
    if not key:
        return []
    try:
        payload = json.loads(read("https://v3.football.api-sports.io/" + endpoint + "?" + query, key))
        return payload.get("response") or []
    except FAILURES:
        return []


def api(endpoint, **params):
    return api_rows(endpoint, urlencode(params), int(time() // 900))


def api_football(league, day, home, away, details):
    if not os.environ.get("API_FOOTBALL_KEY"):
        return
    candidates = [r for r in api("fixtures", date=day)
                  if r["league"]["id"] == API_LEAGUES[league]
                  and all(identity(r["teams"][s]["name"]) == identity(n)
                          for s, n in zip(SIDES, (home, away)))]
    if len(candidates) != 1:
        return
    event = candidates[0]
    fixture = event["fixture"]
    if fixture.get("referee") and not details.get("referee"):
        details["referee"] = fixture["referee"].split(",")[0].strip()
    if (fixture.get("venue") or {}).get("name") and not details.get("stadium"):
        details["stadium"] = fixture["venue"]["name"]
    if fixture["status"]["short"] != "TBD" and fixture.get("date") and not details.get("kickoff"):
        details["kickoff"] = fixture["date"]
    complete = fixture["status"]["short"] in {"FT", "AET", "PEN"}
    if complete and all(isinstance(event["goals"].get(s), int) for s in SIDES):
        details.setdefault("score", [event["goals"][s] for s in SIDES])
    penalties = (event.get("score") or {}).get("penalty") or {}
    if fixture["status"]["short"] == "PEN" and all(isinstance(penalties.get(s), int) for s in SIDES):
        details.setdefault("shootout", [penalties[s] for s in SIDES])
    side_for = {event["teams"][s]["id"]: s for s in SIDES}
    with ThreadPoolExecutor(max_workers=2) as pool:
        full = pool.submit(api, "fixtures", id=fixture["id"])
        unavailable = pool.submit(api, "injuries", fixture=fixture["id"])
        game = next(iter(full.result()), {})
        absences = unavailable.result()
    for record in absences:
        side = side_for.get(record["team"]["id"])
        player = record["player"]
        if not side or not player.get("name") or player.get("type") != "Missing Fixture":
            continue
        reason = str(player.get("reason") or "").lower()
        if any(term in reason for term in ("suspend", "suspension", "red card", "yellow card")):
            field = "suspensions"
        elif not reason or reason in {"missing fixture", "other", "unknown"} or any(
                term in reason for term in ("decision", "personal", "duty", "ineligible", "transfer", "cup tied", "rest", "disciplin", "inactive", "fitness test", "national team", "selection")):
            continue
        else:
            field = "injuries"
        names = details.setdefault(field, {}).setdefault(side, [])
        if player["name"] not in names:
            names.append(player["name"])
    for lineup in game.get("lineups") or []:
        side = side_for.get(lineup["team"]["id"])
        starters = [p["player"]["name"] for p in lineup.get("startXI", []) if p["player"].get("name")]
        bench = [p["player"]["name"] for p in lineup.get("substitutes", []) if p["player"].get("name")]
        if side and len(starters) == 11:
            details.setdefault("lineups", {}).setdefault(side, starters)
            if bench:
                details.setdefault("squads", {}).setdefault(side, starters + bench)
    if not complete:
        return
    for team in game.get("players") or []:
        side = side_for.get(team["team"]["id"])
        ratings = []
        for player in team.get("players", []):
            for stats in player.get("statistics") or []:
                try:
                    rating = float(stats["games"]["rating"])
                except (TypeError, ValueError, KeyError):
                    continue
                if 0 <= rating <= 10:
                    ratings.append({"name": player["player"]["name"], "rating": rating, "source": "API-Football"})
                break
        if side and ratings:
            existing = details.setdefault("ratings", {}).get(side, [])
            published = {identity(r["name"]): r for r in existing if r.get("source") != "Estimated"}
            for r in ratings:
                published.setdefault(identity(r["name"]), r)
            # Providers may abbreviate the same player differently; after receiving
            # official ratings avoid showing duplicate estimated player rows.
            details["ratings"][side] = list(published.values())
    stats = {}
    for team in game.get("statistics") or []:
        side = side_for.get(team["team"]["id"])
        if side:
            for row in team.get("statistics") or []:
                if row.get("value") is not None:
                    stats.setdefault(row["type"], {"name": row["type"]})[side] = row["value"]
    if stats and not details.get("statistics"):
        details["statistics"] = [r for r in stats.values() if all(s in r for s in SIDES)]
    if not details.get("goals"):
        goals = []
        for e in game.get("events") or []:
            if e.get("type") != "Goal" or e.get("detail") == "Missed Penalty" or not e["player"].get("name"):
                continue
            clock = e.get("time") or {}
            minute = str(clock.get("elapsed") or 0) + ("+" + str(clock["extra"]) if clock.get("extra") else "") + "′"
            goals.append({"team": side_for.get(e["team"]["id"]), "minute": minute,
                          "scorer": e["player"]["name"], "assist": (e.get("assist") or {}).get("name")})
        if goals:
            details["goals"] = goals


@lru_cache(maxsize=1)
def archive_evidence():
    sheets, refs = {}, {}
    for path in (Path(__file__).parent / "data").glob("*.csv"):
        with path.open(encoding="utf-8-sig", newline="") as f:
            for row in csv.DictReader(f):
                day = date.fromisoformat(row["match_date"])
                for side in SIDES:
                    players = row.get(side + "_previous_match_starting_xi")
                    gap = (row.get(side + "_days_since_latest_eligible_competition_match")
                           or row.get(side + "_days_since_latest_eligible_league_match"))
                    if players and gap and gap.isdigit() and int(gap) > 0:
                        key = row["competition"], identity(row[side + "_team"])
                        observed = day - timedelta(days=int(gap))
                        sheets.setdefault(key, {})[(day, observed)] = players.split(" | ")
                if row.get("observed_referee") and row.get("statsbomb_match_id"):
                    refs.setdefault(identity(row["observed_referee"]), {})[row["statsbomb_match_id"]] = day
    return sheets, refs


@lru_cache(maxsize=256)
def recent_sheets(league, team_id, cutoff, bucket):
    from espn_match import ESPN_CODES, extract_sheets, summary
    end = date.fromisoformat(cutoff)
    start = end - timedelta(days=100)
    base = f"https://site.api.espn.com/apis/site/v2/sports/soccer/{ESPN_CODES[league]}/teams/{team_id}/schedule"
    calendar_year = league in {"AFCON", "FIFA World Cup", "UEFA EURO"}
    def season(d):
        return d.year if calendar_year else d.year - (d.month < 7)
    for year in range(season(end), season(start) - 1, -1):
        data = json.loads(read(f"{base}?season={year}"))
        recent = []
        for event in data.get("events", []):
            competitions = event.get("competitions") or []
            if (start.isoformat() <= event["date"][:10] < cutoff and competitions and
                    competitions[0].get("status", {}).get("type", {}).get("completed")):
                recent.append(event)
        for event in sorted(recent, key=lambda r: r["date"], reverse=True)[:2]:
            data = summary(league, event["id"])
            # Re-key the requested team by ID regardless of which side it played.
            rosters = [r for r in data.get("rosters", []) if str(r["team"]["id"]) == str(team_id)]
            sheets = extract_sheets(rosters, {str(team_id): "home"})
            starters = sheets["lineups"].get("home")
            if starters:
                return starters, sheets["squads"]["home"]
    return [], []


def projection(league, cutoff, team, team_id, prior_events=()):
    from espn_match import summary, extract_sheets
    earliest = (date.fromisoformat(cutoff) - timedelta(days=100)).isoformat()
    for day, event_id in [(d, i) for d, i in prior_events if earliest <= d < cutoff][:3]:
        try:
            game = summary(league, event_id)
            team_rows = [r for r in game.get("rosters") or [] if str(r["team"]["id"]) == str(team_id)]
            sheets = extract_sheets(team_rows, {str(team_id): "home"})
            if sheets["lineups"].get("home"):
                return sheets["lineups"]["home"], sheets["squads"]["home"]
        except FAILURES:
            continue
    if team_id:
        try:
            starters, squad = recent_sheets(league, team_id, cutoff, int(time() // 3600))
            if starters:
                return starters, squad
        except FAILURES:
            pass
    end = date.fromisoformat(cutoff)
    sheets, _ = archive_evidence()
    eligible = [(observed, players) for (known, observed), players in sheets.get((league, identity(team)), {}).items()
                if known <= end and end - timedelta(days=100) <= observed < end]
    eligible.sort(key=lambda pair: pair[0], reverse=True)
    if eligible:
        starters = list(dict.fromkeys(eligible[0][1]))
        candidates = dict.fromkeys(name for _, sheet in eligible[:4] for name in sheet)
        return starters, list(candidates)[:23]
    return [], []


@lru_cache(maxsize=48)
def league_results(code, year, bucket):
    season = f"{year % 100:02d}{(year+1) % 100:02d}"
    try:
        data = read(f"https://www.football-data.co.uk/mmz4281/{season}/{code}.csv")
        return list(csv.DictReader(io.StringIO(data.decode("utf-8-sig", errors="replace"))))
    except FAILURES:
        return []


def csv_day(raw):
    return datetime.strptime(raw, "%d/%m/%Y" if len(raw) == 10 else "%d/%m/%y").date()


def domestic_evidence(league, day, home, away, details):
    """Join the season archive only on a unique date and both team identities."""
    if league not in {"Premier League", "La Liga", "Bundesliga", "Ligue 1", "Serie A"}:
        return
    when = date.fromisoformat(day)
    if when > date.today():
        return
    rows = league_results(DOMESTIC[league], when.year - (when.month < 7), int(time() // 3600))
    candidates = [r for r in rows if identity(r.get("HomeTeam")) == identity(home)
                  and identity(r.get("AwayTeam")) == identity(away)
                  and r.get("Date") and csv_day(r["Date"]) == when]
    if len(candidates) != 1:
        return
    row = candidates[0]
    if row.get("Referee") and not details.get("referee"):
        details["referee"] = row["Referee"]
    if row.get("FTHG", "").isdigit() and row.get("FTAG", "").isdigit():
        details.setdefault("score", [int(row["FTHG"]), int(row["FTAG"])])
    if not details.get("statistics"):
        columns = {"Shots": ("HS", "AS"), "Shots on target": ("HST", "AST"),
                   "Corners": ("HC", "AC"), "Fouls": ("HF", "AF"),
                   "Yellow cards": ("HY", "AY"), "Red cards": ("HR", "AR")}
        stats = [{"name": label, "home": int(row[h]), "away": int(row[a])}
                 for label, (h, a) in columns.items()
                 if (row.get(h) or "").isdigit() and (row.get(a) or "").isdigit()]
        if stats:
            details["statistics"] = stats


def referee_key(name):
    parts = team_key(name or "").split()
    return (parts[0][0], " ".join(parts[1:])) if len(parts) >= 2 else None


@lru_cache(maxsize=96)
def statsbomb_cards(match_id):
    url = f"https://raw.githubusercontent.com/statsbomb/open-data/master/data/events/{match_id}.json"
    events = json.loads(read(url))
    if not any(e.get("type", {}).get("name") == "Half End" and e.get("period") == 2 for e in events):
        return None
    cards = Counter()
    for e in events:
        event = e.get("foul_committed") or e.get("bad_behaviour") or {}
        name = (event.get("card") or {}).get("name")
        cards[name] += 1
    return (cards["Yellow Card"] + cards["Second Yellow"],
            cards["Red Card"] + cards["Second Yellow"])


def referee_history(league, day, referee):
    name = referee_key(referee)
    cutoff = date.fromisoformat(day)
    year = cutoff.year - (cutoff.month < 7)
    totals = []
    if league in DOMESTIC and name:
        for y in (year, year - 1):
            try:
                rows = league_results(DOMESTIC[league], y, int(time() // 3600))
            except FAILURES:
                continue
            for r in rows:
                if referee_key(r.get("Referee")) != name:
                    continue
                try:
                    match_day = csv_day(r["Date"])
                    if match_day < cutoff:
                        totals.append((int(r["HY"]) + int(r["AY"]), int(r["HR"]) + int(r["AR"])))
                except FAILURES:
                    continue
    source = f"Football-Data.co.uk · {DOMESTIC.get(league, '')} · {year-1}/{str(year)[-2:]} and {year}/{str(year+1)[-2:]}"
    if not totals:
        _, refs = archive_evidence()
        sample = [(d, i) for i, d in refs.get(identity(referee), {}).items() if d < cutoff]
        source = "StatsBomb Open Data · most recent covered prior matches"
        for _, match_id in sorted(sample, reverse=True)[:5]:
            try:
                cards = statsbomb_cards(match_id)
                if cards is not None:
                    totals.append(cards)
            except FAILURES:
                break
    if totals:
        yellow, red = map(sum, zip(*totals))
        return {"yellow": round(yellow/len(totals), 2), "red": round(red/len(totals), 2),
                "games": len(totals), "source": source}


def supplement(league, day, home, away, details):
    """Fill optional information independently; provider outages leave existing evidence intact."""
    try:
        api_football(league, day, home, away, details)
    except FAILURES:
        pass
    if not details.get("statistics") or not details.get("referee"):
        try:
            domestic_evidence(league, day, home, away, details)
        except FAILURES:
            pass
    with ThreadPoolExecutor(max_workers=3) as pool:
        tasks = {}
        for side, team in zip(SIDES, (home, away)):
            if all(details.get(k, {}).get(side) for k in ("squads", "lineups")):
                continue
            team_id = details.get("team_ids", {}).get(side)
            tasks[side] = pool.submit(projection, league, day, team, team_id,
                                      details.get("prior_events", {}).get(str(team_id), []))
        cards = None
        if details.get("referee") and not details.get("referee_cards"):
            cards = pool.submit(referee_history, league, day, details["referee"])
        for side, task in tasks.items():
            try:
                starters, squad = task.result()
            except FAILURES:
                continue
            blocked = {identity(n) for k in ("suspensions", "injuries") for n in details.get(k, {}).get(side, [])}
            confirmed = details.get("squads", {}).get(side)
            allowed = {identity(n) for n in confirmed} if confirmed else None
            eligible = [n for n in dict.fromkeys(starters + squad)
                        if identity(n) not in blocked and (allowed is None or identity(n) in allowed)]
            lineup = details.get("lineups", {}).get(side) or eligible[:11]
            if len(lineup) == 11 and not details.get("lineups", {}).get(side):
                details.setdefault("predicted_lineups", {})[side] = lineup
            if (eligible or lineup) and not confirmed:
                details.setdefault("predicted_squads", {})[side] = list(dict.fromkeys(lineup + eligible))
        if cards:
            try:
                sample = cards.result()
                if sample:
                    details["referee_cards"] = sample
            except FAILURES:
                pass
    return details
