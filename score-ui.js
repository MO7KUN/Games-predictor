function probabilityBar(p) {
  const bar=document.createElement('div');
  bar.className='odds';
  bar.setAttribute('aria-hidden','true');
  for(const key of ['H','D','A']){
    const segment=document.createElement('div');
    segment.style.flexGrow=p[key];
    bar.append(segment);
  }
  return bar;
}
const competitionLogos = {
  "UEFA Champions League": "2.png",
  "UEFA Europa League": "2310.png",
  "UEFA Conference League": "20296.png",
  "UEFA Nations League": "2395.png",
  "UEFA EURO": "74.png",
  "FIFA World Cup": "4.png",
  "AFCON": "76.png",
  "FA Cup": "40.png",
  "Carabao Cup": "41.png",
  "Copa del Rey": "80.png",
  "Coppa Italia": "2192.png",
  "Coupe de France": "182.png",
  "Premier League": "23.png",
  "La Liga": "15.png",
  "Serie A": "12.png",
  "Bundesliga": "10.png",
  "Ligue 1": "9.png"
};
function crestImage(url) {
  if (!url) return document.createDocumentFragment();
  const img = document.createElement('img');
  img.className = 'crest';
  img.alt = '';
  img.decoding = 'async';
  img.addEventListener('error', () => img.remove(), {once:true});
  img.src = url;
  return img;
}
function competitionMark(league) {
  const file = competitionLogos[league];
  return crestImage(file && 'https://a.espncdn.com/i/leaguelogos/soccer/500/' + file);
}
