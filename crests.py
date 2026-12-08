"""ESPN artwork for fixtures, including archive rows without provider IDs."""
import json
from collections import defaultdict
from pathlib import Path

from espn_match import identity

CATALOG = json.loads(Path(__file__).with_name("crest-catalog.json").read_text())
_candidates = defaultdict(set)
for teams in CATALOG.values():
    for name, path in teams.items():
        _candidates[name].add(path)
UNIQUE = {name: next(iter(paths)) for name, paths in _candidates.items() if len(paths) == 1}


def fixture_crests(league, home, away, published=None):
    logos = dict(published or {})
    for side, name in (("home", home), ("away", away)):
        key = identity(name)
        path = CATALOG.get(league, {}).get(key) or UNIQUE.get(key)
        if side not in logos and path:
            logos[side] = "https://a.espncdn.com/i/teamlogos/" + path
    return logos
