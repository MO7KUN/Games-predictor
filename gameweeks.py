"""Competition editions and published rounds shared by results and forecasts."""
from collections import defaultdict
from datetime import date, timedelta
from functools import lru_cache
from time import time
import re
import json

import pandas as pd

from crests import fixture_crests
from competitions import LEAGUES
from cup_feed import fetch_cup, read_scoreboard, round_label, team_key
from match_history import recent, connect, record
from predictor import ROOT
from upcoming import forecast, fetch_season, SPANISH_NAMES

TOURNAMENTS = {"AFCON", "FIFA World Cup", "UEFA EURO"}


def edition(league, day):
    year = day.year
    if league in TOURNAMENTS:
        return str(year)
    start = year - (day.month < 7)
    return f"{start}-{str(start+1)[-2:]}"


@lru_cache(maxsize=1)
def archive():
    return pd.concat([pd.read_csv(path, dtype={"season": str})
                      for path in (ROOT / "data").glob("*.csv")], ignore_index=True)


@lru_cache(maxsize=64)
def feed(league, season, day, refresh):
    if league in LEAGUES:
        return fetch_season(league, int(season[:4]))
    year = int(season[:4])
    if league in TOURNAMENTS:
        # An edition can start in the following calendar year (EURO 2020, AFCON 2023).
        rows = archive()
        dates = rows.loc[(rows.competition == league) & (rows.season == season), "match_date"]
        if not dates.empty:
            start = date.fromisoformat(dates.min()) - timedelta(days=7)
            stop = date.fromisoformat(dates.max()) + timedelta(days=14)
        else:
            start, stop = date(year, 1, 1), date(year, 12, 31)
    else:
        start, stop = date(year, 7, 1), date(year + 1, 6, 30)
        if league == "UEFA Nations League":
            dates = archive().loc[lambda d: (d.competition == league) & (d.season == season), "match_date"]
            if not dates.empty:
                start = min(start, date.fromisoformat(dates.min()))
                stop = max(stop, date.fromisoformat(dates.max()))
    return read_scoreboard(league, start, stop)


@lru_cache(maxsize=16)
def upcoming_editions(league, today, refresh):
    return fetch_cup(league, today, today + timedelta(days=1461), 1)



def league_matchdays(rows):
    """A complete 36-team UEFA league-phase week has one fixture per club."""
    weeks = defaultdict(list)
    for day, home, away in rows:
        monday = date.fromisoformat(day)
        monday -= timedelta(days=monday.weekday())
        weeks[monday].append((day, home, away))
    labels = {}
    for number, monday in enumerate(sorted(weeks), 1):
        fixtures = weeks[monday]
        clubs = {team for _, h, a in fixtures for team in (h, a)}
        if len(fixtures) != 18 or len(clubs) != 36:
            break
        for day, _, _ in fixtures:
            labels[day] = f"League, Matchday {number}"
    return labels


def gameweeks(league, season=None, week=None):
    today = date.today()
    data = archive()
    data = data[data.competition == league]
    current = edition(league, today)
    seasons = set(data.season) | {current}
    notice = ""
    live = []
    try:
        if season is not None:
            live = feed(league, season, today, int(time()//900))
        elif league in TOURNAMENTS:
            live = upcoming_editions(league, today, int(time()//900))
    except (OSError, ValueError, KeyError):
        notice = "Schedule feed unavailable. Showing locally available games."
    if league not in LEAGUES:
        seasons.update(edition(league, date.fromisoformat(m["date"])) for m in live)
    with connect() as con:
        con.execute("""CREATE TABLE IF NOT EXISTS season_schedules
                    (league TEXT, season TEXT, fixtures TEXT, PRIMARY KEY(league,season))""")
        if season is not None:
            if live:
                con.execute("INSERT OR REPLACE INTO season_schedules VALUES (?,?,?)",
                            (league, season, json.dumps(live)))
            else:
                prior = con.execute("SELECT fixtures FROM season_schedules WHERE league=? AND season=?",
                                    (league, season)).fetchone()
                if prior:
                    live = json.loads(prior[0])
                    notice = "Showing the last available season schedule."
        cached = list(con.execute("SELECT day,home,away,h,a FROM results WHERE league=?", (league,)))
    seasons.update(edition(league,date.fromisoformat(r[0])) for r in cached)
    if season is None:
        default = current
        if league in TOURNAMENTS and current not in set(data.season):
            upcoming = sorted(m["date"] for m in live if m["date"] >= today.isoformat())
            default = edition(league, date.fromisoformat(upcoming[0])) if upcoming else max(data.season, default=current)
        return {"seasons": sorted(seasons, reverse=True), "default": default, "notice": notice}
    games = {}
    season_data = data[data.season == season]
    has_playoffs = "Playoffs" in set(season_data.stage.dropna())
    for r in season_data.itertuples():
        label = r.stage if isinstance(r.stage,str) and r.stage else round_label({"date":r.match_date})
        games[r.match_date,r.home_team,r.away_team] = (label,[r.target_home_goals,r.target_away_goals])
    archive_phase = {k for k, (label, _) in games.items()
                     if label == "League phase" or label.startswith("League, Matchday ")}
    archive_days = league_matchdays(archive_phase)
    for k in archive_phase:
        if k[0] in archive_days and games[k][0] == "League phase":
            games[k] = (archive_days[k[0]], games[k][1])
    live_days = league_matchdays((m["date"], m["team1"], m["team2"]) for m in live
                                if m.get("phase") == "league-phase")
    for d,h,a,hg,ag in cached:
        if d in archive_days and (d,h,a) not in games:
            continue
        if edition(league,date.fromisoformat(d))==season:
            games.setdefault((d,h,a),(round_label({"date":d}),[hg,ag]))
    aliases = SPANISH_NAMES if league=="La Liga" else {}
    results=[]
    selected_feed=[]
    metadata = {}
    from espn_match import identity as club_identity
    archived_keys = {(k[0], club_identity(k[1]), club_identity(k[2])): k for k in games}
    by_side = {}
    for key in games:
        for side in (1, 2):
            by_side.setdefault((key[0], side, club_identity(key[side])), set()).add(key)
    for m in live:
        d = date.fromisoformat(m["date"])
        h,a = [aliases.get(m[k],m[k]) for k in ("team1","team2")]
        identities = club_identity(h), club_identity(a)
        existing = archived_keys.get((m["date"], *identities))
        if not existing:
            # A club can play only one fixture in this competition on the same day.
            candidates = set().union(*(by_side.get((m["date"], side, name), set())
                                       for side, name in enumerate(identities, 1)))
            if len(candidates) == 1:
                existing = candidates.pop()
        if not existing and m.get("phase") == "league-phase" and m["date"] in archive_days:
            # All 36 clubs are already represented in this archived matchday.
            continue
        key = existing or (m["date"],h,a)
        _, h, a = key
        score=m.get("score")
        if isinstance(score,dict):
            score=score.get("ft")
        if score is None:
            score=games.get(key,(None,None))[1]
        label = live_days.get(m["date"], round_label(m)) if m.get("phase") == "league-phase" else round_label(m)
        if existing and not games[key][0].startswith("Week of ") and league not in LEAGUES:
            label = games[key][0]
        elif existing and not m.get("round") and m["date"] not in live_days:
            label = games[key][0]
        if label == "Knockout Round Playoffs" and has_playoffs:
            label = "Playoffs"
        games[key]=(label,score)
        metadata[key] = {k: m[k] for k in ("kickoff", "stadium", "final_score", "shootout", "crests") if m.get(k)}
        selected_feed.append({**m, "round": label})
        if score is not None and d<today:
            results.append(dict(match_date=pd.Timestamp(d),home_team=h,away_team=a,target_home_goals=score[0],target_away_goals=score[1]))
    record({"league":league,"fixtures":[]},results)
    rounds=list(dict.fromkeys(games[k][0] for k in sorted(games)))
    if rounds and all(re.fullmatch(r"(?:Matchday|Matchweek|Round) \d+", r, re.I) for r in rounds):
        rounds.sort(key=lambda r: int(r.rsplit(" ", 1)[1]))
    if week is None:
        default=next((games[k][0] for k in sorted(games) if k[0]>=today.isoformat()), rounds[-1] if rounds else None)
        return {"weeks":rounds,"default":default,"notice":notice}
    keys=[k for k in sorted(games) if games[k][0]==week]
    rows={}
    past={k for k in keys if games[k][1] is not None}
    if past:
        for r in recent(league, game_keys=past)["matches"]:
            rows[r["date"],r["home"],r["away"]]=r
    if any(k[0]>today.isoformat() and games[k][1] is None for k in keys):
        batch=[m for m in selected_feed if m.get("score") is not None or round_label(m)==week]
        predicted=forecast(league,1,today,fetch=lambda *args:batch,cup_fetch=lambda *args:batch)
        for r in predicted["fixtures"]:
            identity=(r["date"],team_key(r["home"]),team_key(r["away"]))
            for k in keys:
                if (k[0],team_key(k[1]),team_key(k[2]))==identity:
                    rows[k]=r
    with connect() as con:
        saved = {(d, h, a): (issued, {"H": ph, "D": pd_, "A": pa})
                 for d, h, a, issued, ph, pd_, pa in con.execute(
                     "SELECT day,home,away,issued,h,d,a FROM forecasts WHERE league=?", (league,))}
    matches = []
    for key in keys:
        row = rows.get(key, dict(date=key[0], home=key[1], away=key[2],
                                 score=games[key][1], probabilities=None))
        if key in saved:
            issued, probabilities = saved[key]
            row = {**row, "issued": issued, "probabilities": probabilities}
        match = {**row, **metadata.get(key, {})}
        match["crests"] = fixture_crests(league, key[1], key[2], match.get("crests"))
        matches.append(match)
    return {"notice": notice, "matches": matches}
