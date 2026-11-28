"""Upcoming domestic league forecasts from OpenFootball's season feed."""
import json
from datetime import date, timedelta
from urllib.error import HTTPError
from urllib.request import urlopen

import pandas as pd

from competitions import CUP_CODES
from cup_feed import NATIONAL, fetch_cup, team_key, round_label
from predictor import build_features, estimator, load_matches

CODES = {"Premier League": "en.1", "La Liga": "es.1", "Serie A": "it.1",
         "Bundesliga": "de.1", "Ligue 1": "fr.1"}
SPANISH_NAMES = {
    "Deportivo Alavés": "CD Alavés", "RCD Espanyol de Barcelona": "Espanyol Barcelona",
    "Club Atlético de Madrid": "Atlético Madrid", "Rayo Vallecano de Madrid": "Rayo Vallecano",
    "Real Betis Balompié": "Real Betis", "Real Madrid CF": "Real Madrid",
    "RC Celta de Vigo": "RC Celta", "Real Sociedad de Fútbol": "Real Sociedad",
    "Real Valladolid CF": "Real Valladolid", "RC Deportivo La Coruña": "Deportivo La Coruña",
}


def fetch_season(league, year):
    season = f"{year}-{str(year + 1)[-2:]}"
    url = f"https://raw.githubusercontent.com/openfootball/football.json/master/{season}/{CODES[league]}.json"
    try:
        with urlopen(url, timeout=15) as response:
            return json.load(response)["matches"]
    except HTTPError as exc:
        if exc.code == 404:
            return []
        raise


def forecast(league, matchweeks=1, today=None, fetch=fetch_season, cup_fetch=fetch_cup):
    today = today or date.today()
    if not 1 <= matchweeks <= 6:
        raise ValueError("Choose between 1 and 6 matchweeks")
    end = today + timedelta(days=1461 if league in NATIONAL else 366)
    start_year = today.year - int(today.month < 7)
    end_year = end.year - int(end.month < 7)
    cutoff = pd.Timestamp(today - timedelta(days=2))
    cup = league in CUP_CODES
    history = load_matches([league]) if cup else load_matches()
    history = history[history.match_date <= cutoff].copy()
    aliases = SPANISH_NAMES if league == "La Liga" else {}
    if cup:
        # Map a provider spelling only when its normalized name is unambiguous.
        names = set(history.home_team) | set(history.away_team)
        matches_by_key = {}
        for name in names:
            matches_by_key.setdefault(team_key(name), set()).add(name)
        def resolve(name):
            candidates = matches_by_key.get(team_key(name), set())
            return next(iter(candidates)) if len(candidates) == 1 else name
        batches = [cup_fetch(league, today, end, matchweeks)]
    else:
        resolve = lambda name: aliases.get(name, name)
        batches = (fetch(league, year) for year in range(start_year, end_year + 1))
    results, fixtures = [], []
    for batch_index, batch in enumerate(batches):
        for match in batch:
            day = date.fromisoformat(match["date"])
            score = match.get("score")
            if isinstance(score, dict):
                score = score.get("ft")
            row = dict(competition=league, match_date=pd.Timestamp(day),
                       home_team=resolve(match["team1"]),
                       away_team=resolve(match["team2"]))
            if score is None and today < day <= end:
                fixtures.append(dict(row, matchweek=round_label(match), season_batch=batch_index))
            elif score is not None and day < today:
                h, a = score
                results.append(dict(row, target_home_goals=h, target_away_goals=a,
                                    target_result="H" if h > a else "A" if a > h else "D"))
        if len({(f["season_batch"], f["matchweek"]) for f in fixtures}) >= matchweeks:
            break
    keys = ["competition", "match_date", "home_team", "away_team"]
    eligible_results = [r for r in results if r["match_date"] <= cutoff]
    history = pd.concat([history, pd.DataFrame(eligible_results)], ignore_index=True).drop_duplicates(keys, keep="last")
    history = history.sort_values("match_date").reset_index(drop=True)
    latest = history.loc[history.competition == league, "match_date"].max()
    output = {"league": league, "latest_result": latest.date().isoformat(), "fixtures": []}
    from match_history import record
    if not fixtures:
        record(output, results)
        return output
    future = pd.DataFrame(fixtures).drop_duplicates(keys).sort_values(keys)
    groups = ["season_batch", "matchweek"]
    chosen = future[groups].drop_duplicates().head(matchweeks)
    future = future.merge(chosen, on=groups).sort_values(keys)
    features = build_features(pd.concat([history, future], ignore_index=True))
    model = estimator(True).fit(features.iloc[:len(history)], history.target_result)
    probabilities = model.predict_proba(features.iloc[len(history):])
    for match, probabilities_row in zip(future.itertuples(), probabilities):
        output["fixtures"].append(dict(matchweek=match.matchweek, date=match.match_date.date().isoformat(), home=match.home_team,
            away=match.away_team, probabilities=dict(zip(model.classes_, probabilities_row))))
    record(output, results)
    return output
