"""Competition editions and published rounds shared by results and forecasts."""
from datetime import date, timedelta
from functools import lru_cache
from time import time

import pandas as pd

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
    if season != edition(league, day) and int(season[:4]) < day.year:
        rows = archive()
        dates = rows.loc[(rows.competition == league) & (rows.season == season), "match_date"]
        if not dates.empty:
            start, stop = date.fromisoformat(dates.min()), date.fromisoformat(dates.max())
            return read_scoreboard(league, start, stop)
    return fetch_cup(league, day, day+timedelta(days=1461), 10000)


def gameweeks(league, season=None, week=None):
    today = date.today()
    data = archive()
    data = data[data.competition == league]
    current = edition(league, today)
    seasons = set(data.season) | {current}
    notice = ""
    live = []
    try:
        if league not in LEAGUES or season is not None:
            live = feed(league, season or current, today, int(time()//900))
    except (OSError, ValueError, KeyError):
        notice = "Schedule feed unavailable. Showing locally available games."
    if league not in LEAGUES:
        seasons.update(edition(league, date.fromisoformat(m["date"])) for m in live)
    with connect() as con:
        cached = list(con.execute("SELECT day,home,away,h,a FROM results WHERE league=?", (league,)))
    seasons.update(edition(league,date.fromisoformat(r[0])) for r in cached)
    if season is None:
        default = current
        if league in TOURNAMENTS and current not in set(data.season):
            upcoming = sorted(m["date"] for m in live if m["date"] >= today.isoformat())
            default = edition(league, date.fromisoformat(upcoming[0])) if upcoming else max(data.season, default=current)
        return {"seasons": sorted(seasons, reverse=True), "default": default, "notice": notice}
    games = {}
    for r in data[data.season==season].itertuples():
        label = r.stage if isinstance(r.stage,str) and r.stage else round_label({"date":r.match_date})
        games[r.match_date,r.home_team,r.away_team] = (label,[r.target_home_goals,r.target_away_goals])
    for d,h,a,hg,ag in cached:
        if edition(league,date.fromisoformat(d))==season:
            games.setdefault((d,h,a),(round_label({"date":d}),[hg,ag]))
    aliases = SPANISH_NAMES if league=="La Liga" else {}
    results=[]
    selected_feed=[]
    metadata = {}
    from espn_match import identity as club_identity
    archived_keys = {(k[0], club_identity(k[1]), club_identity(k[2])): k for k in games}
    for m in live:
        d = date.fromisoformat(m["date"])
        h,a = [aliases.get(m[k],m[k]) for k in ("team1","team2")]
        existing = archived_keys.get((m["date"], club_identity(h), club_identity(a)))
        if league not in LEAGUES and edition(league,d)!=season and not existing:
            continue
        key = existing or (m["date"],h,a)
        _, h, a = key
        score=m.get("score")
        if isinstance(score,dict):
            score=score.get("ft")
        if score is None:
            score=games.get(key,(None,None))[1]
        if d<today and score is None and not m.get("final_score"):
            continue
        label=games[key][0] if existing and not m.get("round") else round_label(m)
        games[key]=(label,score)
        metadata[key] = {k: m[k] for k in ("kickoff", "stadium", "final_score", "shootout") if m.get(k)}
        selected_feed.append(m)
        if score is not None and d<today:
            results.append(dict(match_date=pd.Timestamp(d),home_team=h,away_team=a,target_home_goals=score[0],target_away_goals=score[1]))
    record({"league":league,"fixtures":[]},results)
    rounds=list(dict.fromkeys(games[k][0] for k in sorted(games)))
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
        matches.append({**row, **metadata.get(key, {})})
    return {"notice": notice, "matches": matches}
