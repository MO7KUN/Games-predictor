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

    def test_scoreboard_reads_both_calendar_years_and_clips_to_season(self):
        from cup_feed import read_scoreboard
        with patch("cup_feed.scoreboard_year", side_effect=[
                [{"date": "2024-06-01"}, {"date": "2024-09-17"}],
                [{"date": "2025-05-31"}, {"date": "2025-09-01"}]]) as source:
            matches = read_scoreboard("UEFA Champions League", date(2024, 7, 1), date(2025, 6, 30))
        self.assertEqual([m["date"] for m in matches], ["2024-09-17", "2025-05-31"])
        self.assertEqual([c.args[1] for c in source.call_args_list], [2024, 2025])

    def test_round_survives_missing_results_and_provider_outage(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from gameweeks import gameweeks
        row = {"date": "2024-10-01", "team1": "Example A", "team2": "Example B", "round": "Matchday 8"}
        with TemporaryDirectory() as folder, patch("match_history.DB", Path(folder) / "test.db"):
            with patch("gameweeks.feed", return_value=[row]):
                result = gameweeks("La Liga", "2024-25", "Matchday 8")
            self.assertEqual(result["matches"][0]["home"], "Example A")
            with patch("gameweeks.feed", side_effect=OSError()):
                self.assertIn("Matchday 8", gameweeks("La Liga", "2024-25")["weeks"])

    def test_complete_uefa_rounds_are_numbered_and_partial_round_is_not_guessed(self):
        from gameweeks import league_matchdays
        rows = [(day, f"H{i}", f"A{i}") for day in ("2024-09-17", "2024-10-01")
                for i in range(18)]
        rows.append(("2024-10-22", "H0", "A1"))
        self.assertEqual(league_matchdays(rows),
                         {"2024-09-17": "League, Matchday 1", "2024-10-01": "League, Matchday 2"})
