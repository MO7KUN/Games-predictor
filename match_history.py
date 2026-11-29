"""Local forecast snapshots and point-in-time replays for recent results."""
import sqlite3
from datetime import date, datetime, timezone
from pathlib import Path

import pandas as pd

from competitions import LEAGUES
from predictor import build_features, estimator, load_matches

DB = Path(__file__).resolve().parent / "reports" / "forecasts.sqlite3"


def connect():
    DB.parent.mkdir(exist_ok=True)
    con = sqlite3.connect(DB, timeout=15)
    con.execute("""CREATE TABLE IF NOT EXISTS forecasts
        (league, day, home, away, issued, h REAL, d REAL, a REAL,
        PRIMARY KEY(league, day, home, away))""")
    con.execute("""CREATE TABLE IF NOT EXISTS results
        (league, day, home, away, h INTEGER, a INTEGER,
        PRIMARY KEY(league, day, home, away))""")
    return con


def record(report, results):
    issued = datetime.now(timezone.utc).isoformat()
    with connect() as con:
        for f in report["fixtures"]:
            if f["date"] > issued[:10]:
                p = f["probabilities"]
                con.execute("INSERT OR IGNORE INTO forecasts VALUES (?,?,?,?,?,?,?,?)",
                            (report["league"], f["date"], f["home"], f["away"], issued, p["H"], p["D"], p["A"]))
        con.executemany("INSERT OR REPLACE INTO results VALUES (?,?,?,?,?,?)", [
            (report["league"], r["match_date"].date().isoformat(), r["home_team"], r["away_team"],
             r["target_home_goals"], r["target_away_goals"]) for r in results])


def recent(league, week=None, catalog=False, game_keys=None):
    history = load_matches(LEAGUES if league in LEAGUES else [league])
    with connect() as con:
        extra = pd.read_sql_query("""SELECT league AS competition, day AS match_date,
            home AS home_team, away AS away_team, h AS target_home_goals, a AS target_away_goals
            FROM results WHERE league=?""", con, params=[league])
        saved = {(d, h, a): (issued, {"H": ph, "D": pd_, "A": pa})
                 for d,h,a,issued,ph,pd_,pa in con.execute(
                     "SELECT day,home,away,issued,h,d,a FROM forecasts WHERE league=?", (league,))}
    if not extra.empty:
        extra["match_date"] = pd.to_datetime(extra.match_date)
        extra["target_result"] = ["H" if h>a else "A" if a>h else "D"
                                  for h,a in zip(extra.target_home_goals, extra.target_away_goals)]
        history = pd.concat([history, extra], ignore_index=True)
    history = history.drop_duplicates(["competition","match_date","home_team","away_team"],keep="last")
    history = history[history.match_date < pd.Timestamp(date.today())].sort_values("match_date").reset_index(drop=True)
    selected = history[history.competition == league]
    mondays = selected.match_date - pd.to_timedelta(selected.match_date.dt.weekday, unit="D")
    if catalog:
        return {"weeks": sorted(mondays.dt.strftime("%Y-%m-%d").unique(), reverse=True)}
    if game_keys is not None:
        selected = selected[[ (r.match_date.date().isoformat(),r.home_team,r.away_team) in game_keys for r in selected.itertuples() ]]
    elif week:
        selected = selected[mondays.dt.strftime("%Y-%m-%d") == week]
    else:
        selected = selected.tail(12)
    if selected.empty:
        return {"matches": []}
    features = build_features(history)
    rows = []
    for day, group in selected.groupby("match_date", sort=False):
        eligible = history.match_date <= day - pd.Timedelta(days=3)
        model = None
        for i, game in group.iterrows():
            key = (day.date().isoformat(), game.home_team, game.away_team)
            issued, prob = saved.get(key, (None, None))
            if prob is None and history.loc[eligible,"target_result"].nunique() == 3:
                if model is None:
                    model = estimator(True).fit(features[eligible], history.loc[eligible,"target_result"])
                prob = dict(zip(model.classes_, model.predict_proba(features.loc[[i]])[0]))
            rows.append(dict(date=key[0],home=key[1],away=key[2],issued=issued,probabilities=prob,
                             score=[int(game.target_home_goals),int(game.target_away_goals)]))
    return {"matches": rows[::-1]}
