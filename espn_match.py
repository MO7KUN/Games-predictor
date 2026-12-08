"""Match-specific ESPN scoreboard and summary data. Empty fields denote missing coverage."""
from concurrent.futures import ThreadPoolExecutor
import gzip
import json
import math
import re
from datetime import date, timedelta
from functools import lru_cache
from html.parser import HTMLParser
from time import time
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from competitions import CUP_CODES
from cup_feed import team_key

ESPN_CODES = {**CUP_CODES, "Premier League": "eng.1", "La Liga": "esp.1",
              "Serie A": "ita.1", "Bundesliga": "ger.1", "Ligue 1": "fra.1"}
BASE = "https://site.api.espn.com/apis/site/v2/sports/soccer"
SIDES = ("home", "away")
ALIASES = [
    ("CA Osasuna", "Osasuna"), ("Racing Club de Lens", "Lens"),
    ("Real Racing Club de Santander", "Racing Santander"),
    ("RC Deportivo La Coruña", "Deportivo La Coruña", "Deportivo de La Coruña"),
    ("SV 07 Elversberg", "SV Elversberg", "Elversberg"),
    ("Hamburger SV", "Hamburg SV", "Hamburg"), ("Levante UD", "Levante"),
    ("ES Troyes AC", "Troyes"),
    ("Sport Lisboa e Benfica", "SL Benfica", "Benfica"),
    ("1899 Hoffenheim", "TSG 1899 Hoffenheim", "TSG Hoffenheim", "Hoffenheim"),
    ("1. FSV Mainz 05", "Mainz 05", "Mainz"),
    ("Bayern München", "Bayern Munich"), ("Bor. Mönchengladbach", "Borussia Monchengladbach"),
    ("Bayer 04 Leverkusen", "Bayer Leverkusen"), ("1. FC Köln", "FC Cologne", "FC Köln"),
    ("FC Internazionale Milano", "Internazionale", "Inter Milan", "Inter"),
    ("Espanyol Barcelona", "RCD Espanyol de Barcelona", "Espanyol"),
    ("Club Atlético de Madrid", "Atlético de Madrid", "Atlético Madrid", "Atletico Madrid"),
    ("RC Celta", "RC Celta de Vigo", "Celta Vigo"), ("CD Alavés", "Deportivo Alavés", "Alavés"),
    ("Real Betis Balompié", "Real Betis"), ("Rayo Vallecano de Madrid", "Rayo Vallecano"),
    ("Real Sociedad de Fútbol", "Real Sociedad"), ("Athletic Club", "Athletic Bilbao", "Athletic Club Bilbao"),
    ("Real Valladolid", "Valladolid"), 
    ("Stade Brestois 29", "Brest"), ("Olympique Lyonnais", "Lyon"),
    ("Stade Rennais", "Stade Rennais FC 1901", "Rennes"), ("Olympique Marseille", "Olympique de Marseille", "Marseille"),
    ("Korea Republic", "South Korea"), ("IR Iran", "Iran"), ("Türkiye", "Turkey"),
    ("Czechia", "Czech Republic"), ("United States", "USA"), ("Côte d'Ivoire", "Ivory Coast"),
]
NAMES = {team_key(s): team_key(group[0]) for group in ALIASES for s in group}


def identity(name):
    key = team_key(name)
    if key in NAMES:
        return NAMES[key]
    # Some season archives use registered club names while scoreboards use short names.
    key = re.sub(r"^(?:(?:1|ac|aj|as|acf|bc|cd|ea|estac|fsv|ogc|rc|sc|sm|ss|ssc|sv|tsg|uc|ud|us) )+", "", key)
    key = re.sub(r"(?: (?:calcio|cfc|bc|ac|osc|sco|hsc|alsace|\d{4}))+$", "", key)
    return NAMES.get(key, key)


@lru_cache(maxsize=128)
def _json(url, bucket):
    request = Request(url, headers={"Accept": "application/json", "User-Agent": "Games-predictor/1.0"})
    with urlopen(request, timeout=10) as response:
        body = response.read()
    if body.startswith(b"\x1f\x8b"):
        body = gzip.decompress(body)
    return json.loads(body)


def summary(league, event_id):
    return _json(f"{BASE}/{ESPN_CODES[league]}/summary?event={int(event_id)}", int(time() // 600))


def find_fixture(league, day, home, away):
    matchday = date.fromisoformat(day)
    wanted = {"home": identity(home), "away": identity(away)}
    def candidates(offset):
        board_day = matchday + timedelta(days=offset)
        try:
            board = _json(f"{BASE}/{ESPN_CODES[league]}/scoreboard?dates={board_day:%Y%m%d}", int(time() // 600))
        except (OSError, ValueError):
            return []
        return matching_events(board, wanted)

    exact = candidates(0)
    if exact:
        return exact[0] if len(exact) == 1 else (None, None)
    # Season schedules sometimes give a nominal weekend date before TV scheduling.
    with ThreadPoolExecutor(max_workers=3) as pool:
        nearby = {str(event["id"]): (event, game) for batch in pool.map(candidates, (-1, 1, -2, 2, -3, 3))
                  for event, game in batch}
    return next(iter(nearby.values())) if len(nearby) == 1 else (None, None)


def matching_events(board, wanted):
    candidates = []
    for event in board.get("events", []):
        for game in event.get("competitions", []):
            matched = set()
            for club in game.get("competitors", []):
                side, team = club.get("homeAway"), club.get("team", {})
                if side in wanted and wanted[side] in {
                    identity(team[k]) for k in ("displayName", "name", "shortDisplayName", "location")
                    if team.get(k)
                }:
                    matched.add(side)
            if matched == set(SIDES):
                candidates.append((event, game))
    return candidates


def player_name(player):
    return player.get("displayName") or player.get("fullName")


RATING_WEIGHTS = {"totalGoals": 1.0, "goalAssists": 0.7, "saves": 0.15,
                  "yellowCards": -0.3, "redCards": -1.0, "ownGoals": -1.0}
RATING_METHOD = ("Estimated ratings start at 6.0. Each recorded goal adds 1.0, each assist 0.7 "
                 "and each save 0.15. Each yellow card subtracts 0.3, each red card 1.0 and each "
                 "own goal 1.0. Only reported actions count. Scores are rounded to one decimal "
                 "and limited to 0–10. Off-ball play and other unreported actions are excluded.")


def player_rating(p, name):
    stats = {}
    for entry in p.get("stats", []):
        try:
            number = float(entry["value"])
        except (KeyError, ValueError, TypeError):
            continue
        if math.isfinite(number):
            stats[entry.get("name")] = number
    if not (p.get("starter") is True or p.get("subbedIn") is True or stats.get("appearances", 0) > 0):
        return None
    for key in ("rating", "playerRating", "matchRating"):
        if 0 < stats.get(key, 0) <= 10:
            return {"name": name, "rating": stats[key], "source": "Provider"}
    found = stats.keys() & RATING_WEIGHTS.keys()
    if found:
        score = 6.0 + sum(stats[k] * RATING_WEIGHTS[k] for k in sorted(found))
        return {"name": name, "rating": round(min(10.0, max(0.0, score)), 1), "source": "Estimated"}
    return None


def extract_sheets(rosters, ids, completed=False):
    sheets = {key: {} for key in ("squads", "lineups", "ratings")}
    for team in rosters:
        side = ids.get(str(team.get("team", {}).get("id"))) or team.get("homeAway")
        if side not in SIDES:
            continue
        players = team.get("roster", [])
        squad, xi, ratings = [], [], []
        for p in players:
            name = player_name(p.get("athlete", {}))
            if not name or p.get("active") is False:
                continue
            squad.append(name)
            if p.get("starter") is True:
                xi.append(name)
            if completed:
                rating = player_rating(p, name)
                if rating:
                    ratings.append(rating)
        if squad:
            sheets["squads"][side] = squad
        if len(xi) == 11:
            sheets["lineups"][side] = xi
        if ratings:
            sheets["ratings"][side] = ratings
    return sheets


class PostLinks(HTMLParser):
    def __init__(self):
        super().__init__()
        self.posts = {}

    def handle_starttag(self, tag, attrs):
        url = dict(attrs).get("href") or dict(attrs).get("src") or ""
        if re.fullmatch(r"https?://(?:www\.)?(?:(?:twitter|x)\.com/[\w]+/status/\d+|instagram\.com/(?:p|reel)/[\w-]+|bsky\.app/profile/[^/]+/post/[\w-]+)(?:[/#?].*)?", url, re.I):
            self.posts[url] = {"title": f"Post on {urlsplit(url).hostname}", "url": url}


def media(data, event_id):
    articles, posts = {}, PostLinks()
    candidates = [data.get("article", {})]
    for story in (data.get("news") or {}).get("articles", []):
        if str(story.get("gameId")) == event_id or any(
            str(c.get("eventId")) == event_id for c in story.get("categories", [])
        ):
            candidates.append(story)
    for story in filter(None, candidates):
        link = story.get("links", {}).get("web", {}).get("href", "")
        if link.startswith(("https://", "http://")) and story.get("headline"):
            articles[link] = {"url": link, "title": story["headline"]}
        posts.feed(story.get("story") or "")
    return list(articles.values()), list(posts.posts.values())


def details(event, game, data):
    event_id = str(event["id"])
    status = (game.get("status") or event.get("status", {})).get("type", {})
    sides = {c["homeAway"]: c for c in game["competitors"] if c.get("homeAway") in SIDES}
    team_ids = {k: str(v["team"]["id"]) for k, v in sides.items()}
    ids = {v: k for k, v in team_ids.items()}
    info = data.get("gameInfo") or {}
    result = {"event_id": event_id, "team_ids": team_ids, "status": status.get("description"),
              "crests": {side: row["team"]["logo"] for side, row in sides.items() if row["team"].get("logo")},
              "state": status.get("state"),
              "stadium": (info.get("venue") or game.get("venue") or {}).get("fullName")}
    stamp = game.get("date") or event.get("date", "")
    if game.get("timeValid", data.get("header", {}).get("timeValid", True)) and status.get("name") != "STATUS_TIME_TBD" and re.search(r"T.*(?:Z|[+-]\d\d:\d\d)$", stamp):
        result["kickoff"] = stamp
    officials = info.get("officials") or []
    for ref in officials:
        role = ref.get("position") or {}
        if isinstance(role, dict):
            role = role.get("name") or role.get("displayName")
        if (role and role.lower() in {"referee", "center referee", "centre referee"}) or (
            not role and (ref.get("order") == 1 or len(officials) == 1)
        ):
            result["referee"] = player_name(ref)
            break
    if status.get("completed") and all(str(sides[k].get("score", "")).isdigit() for k in SIDES):
        result["score"] = [int(sides[k]["score"]) for k in SIDES]
    if status.get("completed") and all(str(sides[k].get("shootoutScore", "")).isdigit() for k in SIDES):
        result["shootout"] = [int(sides[k]["shootoutScore"]) for k in SIDES]
        result["shootout_winner"] = next((sides[k]["team"].get("displayName") for k in SIDES
                                          if sides[k].get("winner") is True), None)
    result.update(extract_sheets(data.get("rosters") or [], ids, status.get("completed")))
    if any(r["source"] == "Estimated" for group in result["ratings"].values() for r in group):
        result["rating_method"] = RATING_METHOD
    goals = []
    for play in data.get("keyEvents") or game.get("details") or []:
        if not play.get("scoringPlay") or play.get("shootout"):
            continue
        athletes = [p.get("athlete", {}) for p in play.get("participants", [])] or play.get("athletesInvolved", [])
        side = ids.get(str(play.get("team", {}).get("id")))
        if not athletes or not side:
            continue
        own = play.get("ownGoal") or "own goal" in play.get("type", {}).get("text", "").lower()
        scorer = player_name(athletes[0])
        if scorer:
            goals.append({"team": side, "minute": play.get("clock", {}).get("displayValue"),
                          "scorer": scorer + (" (own goal)" if own else ""),
                          "assist": player_name(athletes[1]) if len(athletes) > 1 and not own else None})
    result["goals"] = goals
    stats = {}
    for group in (data.get("boxscore") or {}).get("teams") or sides.values():
        side = ids.get(str(group.get("team", {}).get("id")))
        if not side:
            continue
        for stat in group.get("statistics", []):
            if not stat.get("name") or stat.get("displayValue") is None:
                continue
            row = stats.setdefault(stat["name"], {"name": stat.get("label") or stat.get("displayName") or stat["name"], "home": None, "away": None})
            row[side] = stat["displayValue"]
    result["statistics"] = list(stats.values())
    result["injuries"], result["suspensions"] = {}, {}
    for group in data.get("injuries") or []:
        side = ids.get(str(group.get("team", {}).get("id")))
        if not side:
            continue
        for injury in group.get("injuries", []):
            name = player_name(injury.get("athlete", {}))
            if name:
                label = "suspensions" if "suspen" in str(injury).lower() else "injuries"
                result[label].setdefault(side, []).append(name)
    result["articles"], result["social"] = media(data, event_id)
    return result


def enrich(league, day, home, away):
    try:
        event, game = find_fixture(league, day, home, away)
    except (OSError, ValueError, KeyError):
        return {}
    if not event:
        return {}
    try:
        data = summary(league, event["id"])
    except (OSError, ValueError, KeyError):
        data = {}
    result = details(event, game, data)
    recent = {}
    for team in data.get("lastFiveGames") or []:
        team_id = str(team.get("team", {}).get("id"))
        prior = [e for e in team.get("events", []) if e.get("gameResult") in {"W", "L", "D", "T"}
                 and e.get("id") and e.get("gameDate") and team_id in
                 {str(e.get("homeTeamId")), str(e.get("awayTeamId"))}]
        recent[team_id] = [(e["gameDate"][:10], e["id"]) for e in
                           sorted(prior, key=lambda e: e["gameDate"], reverse=True)]
    result["prior_events"] = recent
    return result
