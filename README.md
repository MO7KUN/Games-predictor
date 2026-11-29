# Games predictor

A Python command-line project for forecasting regulation-time home wins, draws and away wins. The first model covers La Liga, Premier League, Serie A, Bundesliga and Ligue 1. Two historical CSV files include 17 competitions for further experiments.

## Quick start on Linux Mint

```bash
git clone https://github.com/MO7KUN/Games-predictor.git
cd Games-predictor
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
code .
```

In VS Code, select the Python interpreter at `.venv/bin/python`.

## Forecast upcoming matches

Run `python app.py` and open http://127.0.0.1:8000. Select a league and the next one, two or three matchweeks, then choose **Load forecasts**. The app fetches OpenFootball season JSON on each request. Coverage and update speed depend on the league. Check the latest eligible result date shown above the fixtures. A long gap means recent team form may be missing.

For the terminal, run `python predictor.py upcoming --league "La Liga" --matchweeks 1`. Both interfaces use the same model. Fixtures start tomorrow to avoid ambiguous same-day kickoff times. History includes completed results through two days before today, ensuring the three-day buffer for the earliest fixture. Later fixtures in the window use the same information available today. New clubs start at 1500 Elo. Running the app requires Internet access to raw.githubusercontent.com.

## Historical evaluation and replay

```bash
python predictor.py backtest
python predictor.py teams --league "La Liga"
python predictor.py predict --league "La Liga" --home "FC Barcelona" --away "Real Madrid" --date 2025-05-11
```

The last command replays a historical fixture. Supply team names as printed by the teams command. Forecasts use the bundled historical snapshot. The command prints the date of the latest available result in the selected league so you can judge freshness.

## Evaluation

The backtest trains on earlier seasons and writes match-level probabilities to `reports/validation_predictions.csv`. Log loss on the included data:

| Validation season | Fixtures | League frequencies | Recent form | Recent form + Elo |
|---|---:|---:|---:|---:|
| 2023–24 | 1,752 | 1.0766 | 1.0141 | 0.9781 |
| 2024–25 | 1,732 | 1.0786 | 1.0282 | 0.9873 |

Each league has a separate team history. Features include the last five eligible results, goals, points, elapsed days, prior match count, and the difference in team Elo. Ratings start at 1500 with an update factor of 20. Each forecast uses results dated at least three calendar days earlier. Predict refits logistic regression using eligible historical matches. Validation fits once at each season boundary. The backtest reserves 2025–26 for future evaluation.

## Data and attribution

Match results are derived from [OpenFootball](https://github.com/openfootball), including the football.json, national cup, European club, and international tournament archives. Selected observed stadium, referee, previous lineup and discipline data derive from [StatsBomb Open Data](https://github.com/statsbomb/open-data). Please credit StatsBomb when using those fields and consult the upstream usage terms. Coverage varies by season and competition. Home in neutral fixtures means the designated first side.

The model computes its inputs directly from historical results. Injury reports, weather forecasts, confirmed suspensions and live fixture updates would require additional timestamped sources. The historical club labels follow the CSVs, so a spelling change can split a team's history.

## Cups and international tournaments

The competition selector and all fixture CLI commands also support the UEFA Champions, Europa and Conference Leagues, UEFA EURO, UEFA Nations League, FIFA World Cup, AFCON, FA Cup, Carabao Cup, Copa del Rey, Coppa Italia and Coupe de France. Example:

```bash
python predictor.py upcoming --league "UEFA Champions League" --matchweeks 2
python predictor.py teams --league "FA Cup"
```

Cup forecasts use the selected competition's historical data and ESPN scoreboards. The web app displays only dated fixtures with two named teams, from tomorrow onward. National competitions search published pairings up to four years ahead. An empty list means no named future pairing was found. Club cups can use the Open Matchday fixture archive if ESPN is empty or unavailable. Results are regulation-time home/draw/away probabilities; a knockout draw can lead to extra time or penalties. For a neutral fixture, home denotes the first-listed team. The latest 90 days of clearly identified regulation-time finals can supplement the archive. Clubs without recognized competition history start at the initial Elo rating. Small archives, neutral venues and changes in team names limit accuracy. The published five-league backtest does not evaluate the cup models.

The web app groups scheduled matches by the published matchday or cup round. Where a feed omits that label it shows the calendar week beginning Monday. Open **Past games** at http://127.0.0.1:8000/past-games to select a competition, a Monday–Sunday calendar week, and either all games or a specific fixture. The archive pairs regulation-time scores with the first forecast saved locally before match day. Older games use a labeled replay fitted only on results at least three days older. Saved predictions and refreshed scores persist in `reports/forecasts.sqlite3`.
