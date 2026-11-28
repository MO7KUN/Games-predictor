"""Competition names shared by the CLI, model and fixture providers."""
LEAGUES = ["Bundesliga", "La Liga", "Ligue 1", "Premier League", "Serie A"]
CUP_CODES = {
    "UEFA Champions League": "uefa.champions",
    "UEFA Europa League": "uefa.europa",
    "UEFA Conference League": "uefa.europa.conf",
    "UEFA Nations League": "uefa.nations",
    "UEFA EURO": "uefa.euro",
    "FIFA World Cup": "fifa.world",
    "AFCON": "caf.nations",
    "FA Cup": "eng.fa",
    "Carabao Cup": "eng.league_cup",
    "Copa del Rey": "esp.copa_del_rey",
    "Coppa Italia": "ita.coppa_italia",
    "Coupe de France": "fra.coupe_de_france",
}
COMPETITIONS = LEAGUES + list(CUP_CODES)
