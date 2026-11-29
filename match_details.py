"""Merge independently available match evidence without changing model forecasts."""
from concurrent.futures import ThreadPoolExecutor

import pandas as pd

import espn_match
import statsbomb_match
from gameweeks import archive
from match_evidence import supplement


def details(league, day, home, away):
    data = archive()
    rows = data[(data.competition == league) & (data.match_date == day)
                & (data.home_team == home) & (data.away_team == away)]
    row = rows.iloc[0].dropna() if not rows.empty else {}
    result = {}
    for key, column in (("stadium", "observed_stadium"), ("referee", "observed_referee"),
                        ("location", "observed_ground_or_location")):
        if column in row:
            result[key] = str(row[column])
    with ThreadPoolExecutor(max_workers=2) as pool:
        sources = [pool.submit(espn_match.enrich, league, day, home, away)]
        if pd.notna(row.get("statsbomb_match_id")):
            sources.append(pool.submit(statsbomb_match.enrich, int(row["statsbomb_match_id"]), home, away))
        for source in sources:
            try:
                fields = source.result()
            except (OSError, ValueError, KeyError):
                continue
            for key, value in fields.items():
                if isinstance(value, dict):
                    existing = result.setdefault(key, {})
                    for side, items in value.items():
                        if items and not existing.get(side):
                            existing[side] = items
                elif value and not result.get(key):
                    result[key] = value
    supplement(league, day, home, away, result)
    return result
