"""Export selected public schedules from a local Games Predictor cache."""
import argparse
import json
import sqlite3
from datetime import date
from pathlib import Path

from gameweeks import league_matchdays, round_label, SPANISH_NAMES

LEAGUE_FILES = {"La Liga": "la-liga", "UEFA Champions League": "champions-league"}


def export(db, league, season):
    raw = db.execute("SELECT fixtures FROM season_schedules WHERE league=? AND season=?",
                     (league, season)).fetchone()
    if raw is None:
        raise ValueError(f"No cached public schedule for {league} {season}")
    fixtures = json.loads(raw[0])
    labels = league_matchdays((m["date"], m["team1"], m["team2"]) for m in fixtures
                              if m.get("phase") == "league-phase")
    saved = {(day, home, away): (issued, ph, pd, pa)
             for day, home, away, issued, ph, pd, pa in db.execute(
                 "SELECT day,home,away,issued,h,d,a FROM forecasts WHERE league=?", (league,))}
    aliases = SPANISH_NAMES if league == "La Liga" else {}
    rows = []
    for m in sorted(fixtures, key=lambda m: (m["date"], m["team1"], m["team2"])):
        day, home, away = m["date"], aliases.get(m["team1"], m["team1"]), aliases.get(m["team2"], m["team2"])
        label = labels.get(day, round_label(m)) if m.get("phase") == "league-phase" else round_label(m)
        score = m.get("score")
        if isinstance(score, dict):
            score = score.get("ft")
        prediction = saved.get((day, home, away))
        compact = [label, day, home, away, score, m.get("kickoff"), m.get("stadium"),
                   list(prediction) if prediction else None]
        while compact[-1] is None:
            compact.pop()
        rows.append(compact)
    return {"asOf": date.today().isoformat(), "season": season, "rows": rows}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path)
    parser.add_argument("league", choices=LEAGUE_FILES)
    parser.add_argument("season")
    args = parser.parse_args()
    with sqlite3.connect(args.database.resolve().as_uri() + "?mode=ro", uri=True) as db:
        print(json.dumps(export(db, args.league, args.season), ensure_ascii=False, separators=(",", ":")))
