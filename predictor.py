"""Forecast regulation-time results in the five domestic leagues."""
import argparse
from collections import defaultdict, deque
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import log_loss
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

ROOT = Path(__file__).resolve().parent
from competitions import COMPETITIONS, LEAGUES
CLASSES = ["A", "D", "H"]
SIDES = ["home", "away"]
STATS = ["scored", "conceded", "points", "previous_games", "gap_days"]
NUMERIC = [f"{side}_{stat}" for side in SIDES for stat in STATS]


def load_matches(competitions=LEAGUES):
    columns = ["competition", "match_date", "home_team", "away_team",
               "target_home_goals", "target_away_goals", "target_result"]
    files = ["la_liga_matches.csv", "football_matches_16_competitions.csv"]
    games = pd.concat([pd.read_csv(ROOT / "data" / f, usecols=columns,
                                   parse_dates=["match_date"]) for f in files])
    games = games[games.competition.isin(competitions)].sort_values("match_date")
    if games.duplicated(columns[:4]).any() or games[columns].isna().any().any():
        raise ValueError("Missing or duplicate league fixtures")
    return games.reset_index(drop=True)


def build_features(games):
    ratings = defaultdict(lambda: 1500.0)
    history = defaultdict(lambda: deque(maxlen=5))
    counts = defaultdict(int)
    pending = deque()
    rows = []
    for game in games.itertuples(index=False):
        cutoff = game.match_date - pd.Timedelta(days=3)
        while pending and pending[0].match_date <= cutoff:
            past = pending.popleft()
            home = (past.competition, past.home_team)
            away = (past.competition, past.away_team)
            expected = 1 / (1 + 10 ** ((ratings[away] - ratings[home]) / 400))
            actual = {"H": 1, "D": 0.5, "A": 0}[past.target_result]
            delta = 20 * (actual - expected)
            ratings[home] += delta
            ratings[away] -= delta
            goals = (past.target_home_goals, past.target_away_goals)
            for team, scored, conceded in [(home, *goals), (away, *goals[::-1])]:
                points = 3 if scored > conceded else int(scored == conceded)
                history[team].append((past.match_date, scored, conceded, points))
                counts[team] += 1
        home = (game.competition, game.home_team)
        away = (game.competition, game.away_team)
        row = {"competition": game.competition, "elo_diff": ratings[home] - ratings[away]}
        for side, team in zip(SIDES, [home, away]):
            recent = history[team]
            for index, stat in enumerate(STATS[:3], start=1):
                row[f"{side}_{stat}"] = np.mean([x[index] for x in recent]) if recent else np.nan
            row[f"{side}_previous_games"] = counts[team]
            row[f"{side}_gap_days"] = (game.match_date - recent[-1][0]).days if recent else np.nan
        rows.append(row)
        if pd.notna(game.target_result):
            pending.append(game)
    return pd.DataFrame(rows)


def estimator(elo):
    numeric = make_pipeline(SimpleImputer(strategy="median", add_indicator=True), StandardScaler())
    transform = ColumnTransformer([
        ("numeric", numeric, NUMERIC + (["elo_diff"] if elo else [])),
        ("league", OneHotEncoder(handle_unknown="ignore"), ["competition"]),
    ])
    return make_pipeline(transform, LogisticRegression(max_iter=2000))


def backtest(games):
    games = games[games.match_date < "2025-07-01"]
    features = build_features(games)
    blocks = []
    for year in [2023, 2024]:
        start = pd.Timestamp(year, 7, 1)
        train = games.match_date < start
        valid = games.match_date.between(start, pd.Timestamp(year + 1, 6, 30))
        report = games.loc[valid, ["match_date", "competition", "home_team", "away_team", "target_result"]].copy()
        rates = pd.crosstab(games.loc[train, "competition"], games.loc[train, "target_result"], normalize="index")
        forecasts = {"frequency": rates.loc[report.competition, CLASSES].to_numpy()}
        for name, elo in [("form", False), ("form_elo", True)]:
            model = estimator(elo).fit(features[train], games.loc[train, "target_result"])
            forecasts[name] = model.predict_proba(features[valid])
        for name, probabilities in forecasts.items():
            report[[f"{name}_{label}" for label in CLASSES]] = probabilities
            print(year, name, len(report), round(log_loss(report.target_result, probabilities, labels=CLASSES), 4))
        blocks.append(report)
    folder = ROOT / "reports"
    folder.mkdir(exist_ok=True)
    pd.concat(blocks).to_csv(folder / "validation_predictions.csv", index=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("backtest")
    for command in ["teams", "predict"]:
        sub = commands.add_parser(command)
        sub.add_argument("--league", choices=COMPETITIONS, required=True)
        if command == "predict":
            for field in ["home", "away", "date"]:
                sub.add_argument("--" + field, required=True)
    upcoming = commands.add_parser("upcoming", help="Forecast scheduled fixtures")
    upcoming.add_argument("--league", choices=COMPETITIONS, default="La Liga")
    upcoming.add_argument("--matchweeks", type=int, choices=range(1, 7), metavar="1-6", default=1)
    args = parser.parse_args()
    if args.command == "upcoming":
        from upcoming import forecast
        try:
            report = forecast(args.league, args.matchweeks)
        except (OSError, ValueError, KeyError) as exc:
            parser.exit(1, f"Could not load the fixture feed: {exc}\n")
        print("Latest eligible result:", report["latest_result"])
        for fixture in report["fixtures"]:
            p = fixture["probabilities"]
            print(f"{fixture['matchweek']}  {fixture['date']}  {fixture['home']} vs {fixture['away']}  "
                  f"Home {p['H']:.1%}  Draw {p['D']:.1%}  Away {p['A']:.1%}")
        if not report["fixtures"]:
            print("No upcoming fixtures with two named teams were found in the published schedule.")
        return
    games = load_matches(LEAGUES if args.command == "backtest" or args.league in LEAGUES else [args.league])
    if args.command == "backtest":
        backtest(games)
        return
    if args.command == "predict":
        date = pd.Timestamp(args.date)
        games = games[games.match_date <= date - pd.Timedelta(days=3)].copy()
    league = games[games.competition == args.league]
    teams = set(league.home_team) | set(league.away_team)
    if args.command == "teams":
        print("\n".join(sorted(teams)))
        return
    if args.home == args.away or not {args.home, args.away} <= teams:
        parser.error("Choose two distinct clubs with prior league history. See the teams command.")
    fixture = dict(match_date=date, competition=args.league, home_team=args.home, away_team=args.away)
    features = build_features(pd.concat([games, pd.DataFrame([fixture])], ignore_index=True))
    model = estimator(True).fit(features.iloc[:-1], games.target_result)
    print("Latest available league result:", league.match_date.max().date())
    for label, p in zip(model.classes_, model.predict_proba(features.tail(1))[0]):
        print({"A": args.away, "D": "Draw", "H": args.home}[label], f"{p:.1%}")


if __name__ == "__main__":
    main()
