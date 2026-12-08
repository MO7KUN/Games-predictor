"""Deliver published team sheets before slower supplementary sources finish."""
from copy import deepcopy
from functools import lru_cache
from time import time

import espn_match
import statsbomb_match
from crests import fixture_crests
from gameweeks import archive
from match_evidence import supplement


@lru_cache(maxsize=128)
def primary(league, day, home, away, refresh):
    data = archive()
    rows = data[(data.competition == league) & (data.match_date == day)
                & (data.home_team == home) & (data.away_team == away)]
    row = rows.iloc[0].dropna() if not rows.empty else {}
    result = espn_match.enrich(league, day, home, away)
    result["crests"] = fixture_crests(league, home, away, result.get("crests"))
    for key, column in (("stadium", "observed_stadium"), ("referee", "observed_referee"),
                        ("location", "observed_ground_or_location")):
        if column in row and not result.get(key):
            result[key] = str(row[column])
    if "statsbomb_match_id" in row:
        result["statsbomb_match_id"] = int(row["statsbomb_match_id"])
    return result


def details(league, day, home, away, refresh=None):
    result = deepcopy(primary(league, day, home, away, refresh or int(time() // 300)))
    if result.get("statsbomb_match_id"):
        fields = statsbomb_match.enrich(result["statsbomb_match_id"], home, away)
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
