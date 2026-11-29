"""Match squads, scorers and team totals from StatsBomb Open Data."""
import json
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from time import time
from urllib.request import Request, urlopen

from cup_feed import team_key

BASE = "https://raw.githubusercontent.com/statsbomb/open-data/master/data"
SIDES = ("home", "away")


def fetch(kind, match_id):
    request = Request(f"{BASE}/{kind}/{match_id}.json", headers={"User-Agent": "Games-predictor/1.0"})
    try:
        with urlopen(request, timeout=5) as response:
            result = json.load(response)
            return result if isinstance(result, list) else []
    except (OSError, ValueError):
        return []


def side_map(teams, home, away):
    # Open Data's lineup array order varies. A single exact normalized match
    # between the two participating teams also identifies its opponent.
    if len(teams) != 2:
        return {}
    keys = {side: team_key(name) for side, name in zip(SIDES, (home, away))}
    if keys["home"] == keys["away"]:
        return {}
    result = {}
    for team_id, name in teams.items():
        for side in SIDES:
            if team_key(name) == keys[side]:
                result[team_id] = side
    if len(result) == 1:
        team_id = next(iter(teams.keys() - result.keys()))
        result[team_id] = next(iter(set(SIDES) - set(result.values())))
    return result if len(set(result.values())) == 2 else {}


def parse(rosters, events, home, away):
    teams = {row["team_id"]: row["team_name"] for row in rosters}
    for event in events:
        team = event.get("team", {})
        if team.get("id") and team.get("name"):
            teams[team["id"]] = team["name"]
    sides = side_map(teams, home, away)
    if not sides:
        return {}
    result = {}
    for row in rosters:
        names = [p["player_name"] for p in row.get("lineup", []) if p.get("player_name")]
        if names:
            result.setdefault("squads", {})[sides[row["team_id"]]] = names

    passes = {e["id"]: e for e in events if e.get("type", {}).get("name") == "Pass" and "id" in e}
    goals = []
    counts = {side: Counter() for side in SIDES}
    full_time = False
    for event in events:
        period = event.get("period", 0)
        side = sides.get(event.get("team", {}).get("id"))
        if not side or period not in (1, 2, 3, 4):
            continue
        kind = event.get("type", {}).get("name")
        player = event.get("player", {}).get("name", "")
        if kind == "Starting XI":
            names = [p["player"]["name"] for p in event.get("tactics", {}).get("lineup", [])
                     if p.get("player", {}).get("name")]
            if len(names) == 11:
                result.setdefault("lineups", {})[side] = names
        if kind == "Half End" and period >= 2:
            full_time = True
        assist = None
        if kind == "Shot":
            shot = event.get("shot", {})
            counts[side]["Shots"] += 1
            if shot.get("outcome", {}).get("name") != "Goal":
                continue
            source = passes.get(shot.get("key_pass_id"), {})
            if source.get("pass", {}).get("goal_assist") and source.get("team") == event.get("team"):
                assist = source.get("player", {}).get("name")
        elif kind == "Own Goal Against":
            # Each own goal may also have a counterpart "Own Goal For" event.
            side = "away" if side == "home" else "home"
            player = f"{player} (own goal)" if player else "Own goal"
        else:
            if kind == "Pass":
                counts[side]["Passes attempted"] += 1
                if event.get("pass", {}).get("type", {}).get("name") == "Corner":
                    counts[side]["Corners taken"] += 1
            continue
        goals.append({"team": side, "minute": str(event["minute"]) + "′", "scorer": player or "Unlisted scorer",
                      "assist": assist})
    if full_time:
        result["goals"] = goals
        result["statistics"] = [{"name": name, **{side: counts[side][name] for side in SIDES}}
                                for name in ("Shots", "Corners taken", "Passes attempted")]
    return result


@lru_cache(maxsize=48)
def _enrich(match_id, home, away, refresh_hour):
    with ThreadPoolExecutor(max_workers=2) as pool:
        rosters, events = pool.map(lambda kind: fetch(kind, match_id), ("lineups", "events"))
    if not rosters and not events:
        raise OSError("StatsBomb match temporarily unavailable")
    return parse(rosters, events, home, away)


def enrich(match_id, home, away):
    try:
        # CSV integer columns with missing values can be represented as floats.
        parsed = int(match_id)
        if parsed <= 0 or float(match_id) != parsed:
            return {}
        return _enrich(parsed, home, away, int(time() // 3600)).copy()
    except (TypeError, ValueError, OverflowError, OSError, KeyError):
        return {}
