import unittest
from datetime import date
from unittest.mock import patch

from cup_feed import fetch_cup, scoreboard_matches
from espn_match import identity


class MatchPageRegressionTests(unittest.TestCase):
    def test_knockout_final_keeps_shootout_separate_from_regulation_training(self):
        teams = [
            {"homeAway": side, "team": {"displayName": name}, "score": "3", "shootoutScore": penalties}
            for side, name, penalties in [("home", "Argentina", "4"), ("away", "France", "2")]
        ]
        game = {"competitors": teams, "status": {"type": {"completed": True}, "period": 5}}
        event = {"date": "2022-12-18T15:00Z", "competitions": [game]}
        match, = scoreboard_matches({"events": [event]})
        self.assertEqual(match["final_score"], [3, 3])
        self.assertEqual(match["shootout"], [4, 2])
        self.assertNotIn("score", match)

    def test_recent_results_survive_empty_future_schedule(self):
        today = date(2026, 11, 29)
        result = {"date": "2026-11-27", "team1": "France", "team2": "Germany", "score": [1, 0]}
        def scoreboard(competition, start, stop):
            return [result] if stop == today else []
        with patch("cup_feed.read_scoreboard", side_effect=scoreboard):
            self.assertEqual(fetch_cup("UEFA EURO", today, date(2027, 1, 1)), [result])

    def test_archive_benfica_name_resolves_to_espn_team(self):
        self.assertEqual(identity("Sport Lisboa e Benfica (POR)"), identity("Benfica"))

    def test_fixture_lookup_recovers_from_nominal_date_and_provider_name(self):
        from espn_match import find_fixture
        teams = [{"homeAway": s, "team": {"displayName": n}} for s, n in
                 [("home", "Osasuna"), ("away", "Elche")]]
        event = {"id": "42", "competitions": [{"competitors": teams}]}
        def board(url, bucket):
            return {"events": [event] if url.endswith("20261204") else []}
        with patch("espn_match._json", side_effect=board):
            actual, _ = find_fixture("La Liga", "2026-12-06", "CA Osasuna", "Elche CF")
        self.assertEqual(actual["id"], "42")

    def test_projection_uses_only_earlier_team_sheet(self):
        from match_evidence import projection
        players = [{"starter": True, "athlete": {"displayName": f"Player {i}"}} for i in range(11)]
        data = {"rosters": [{"team": {"id": "7"}, "roster": players}]}
        prior = [("2026-12-07", "future"), ("2026-12-01", "past")]
        with patch("espn_match.summary", return_value=data) as summary:
            starters, squad = projection("La Liga", "2026-12-06", "CA Osasuna", "7", prior)
        summary.assert_called_once_with("La Liga", "past")
        self.assertEqual(len(starters), 11)
        self.assertEqual(squad, starters)
