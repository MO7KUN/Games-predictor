/* The Python API is authoritative. GitHub Pages can browse the shipped archive. */
const gameweekData = (() => {
  const sources = new Map();
  const notice = 'Archive view. Live updates and detailed match feeds require the Python service.';
  let staticSite = false;
  const snapshots = {'La Liga': 'la-liga', 'UEFA Champions League': 'champions-league'};

  function readFile(url, parse) {
    if (!sources.has(url)) {
      sources.set(url, fetch(url).then(response => {
        if (!response.ok) throw new Error('Could not load the published match archive.');
        return response[parse]();
      }).catch(error => { sources.delete(url); throw error; }));
    }
    return sources.get(url);
  }

  function csv(raw) {
    const rows = [];
    let row = [], value = '', quoted = false;
    for (let i = 0; i < raw.length; i++) {
      const ch = raw[i];
      if (quoted) {
        if (ch === '"' && raw[i + 1] === '"') { value += '"'; i++; }
        else if (ch === '"') quoted = false;
        else value += ch;
      } else if (ch === '"' && !value) quoted = true;
      else if (ch === ',') { row.push(value); value = ''; }
      else if (ch === '\n' || ch === '\r') {
        if (ch === '\r' && raw[i + 1] === '\n') i++;
        row.push(value); rows.push(row); row = []; value = '';
      } else value += ch;
    }
    if (row.length || value) rows.push([...row, value]);
    return rows;
  }

  function monday(day) {
    const d = new Date(day + 'T00:00:00Z');
    d.setUTCDate(d.getUTCDate() - (d.getUTCDay() + 6) % 7);
    return d.toISOString().slice(0, 10);
  }

  const archiveFiles = new Map();
  function loadArchive(liga) {
    const file = liga ? './data/la_liga_matches.csv' : './data/football_matches_16_competitions.csv';
    if (!archiveFiles.has(file)) archiveFiles.set(file, readFile(file, 'text').then(raw => {
      const [header, ...rows] = csv(raw);
      const col = Object.fromEntries(header.map((key, i) => [key, i]));
      const grouped = new Map();
      for (const row of rows) {
        if (!row[col.match_date] || !row[col.competition]) continue;
        const league = row[col.competition], season = row[col.season], date = row[col.match_date];
        const home = row[col.home_team], away = row[col.away_team];
        const h = row[col.target_home_goals], a = row[col.target_away_goals];
        const score = /^\d+$/.test(h) && /^\d+$/.test(a) ? [Number(h), Number(a)] : null;
        const stage = row[col.stage] || 'Week of ' + monday(date);
        if (!grouped.has(league)) grouped.set(league, new Map());
        const seasons = grouped.get(league);
        if (!seasons.has(season)) seasons.set(season, []);
        seasons.get(season).push([stage, {date, home, away, score,
          stadium: row[col.observed_stadium] || row[col.observed_ground_or_location] || undefined}]);
      }
      return grouped;
    }).catch(error => { archiveFiles.delete(file); throw error; }));
    return archiveFiles.get(file);
  }

  async function archive(params) {
    const league = params.get('league') || 'La Liga';
    const season = params.get('season'), week = params.get('week');
    const grouped = await loadArchive(league === 'La Liga');
    const editions = new Map(grouped.get(league) || []);
    const slug = snapshots[league];
    const snapshot = slug ? await readFile('./data/published-' + slug + '.json', 'json').catch(() => null) : null;
    if (snapshot) editions.set(snapshot.season, snapshot.rows.map(row => {
      const [stage, date, home, away, score, kickoff, stadium, saved] = row;
      const [issued, H, D, A] = saved || [];
      return [stage, {date, home, away, score, kickoff, stadium, issued, probabilities: saved ? {H, D, A} : null}];
    }));
    const editionNotice = snapshot && season === snapshot.season
      ? 'Schedule snapshot from ' + snapshot.asOf + '. Not live.' : notice;
    if (!season) {
      const seasons = [...editions.keys()].sort().reverse();
      return {seasons, default: seasons[0] || null, notice};
    }
    const fixtures = [...(editions.get(season) || [])].sort((a, b) => a[1].date.localeCompare(b[1].date));
    if (!week) {
      const weeks = [...new Set(fixtures.map(([stage]) => stage))];
      if (weeks.every(stage => /^(Matchday|Matchweek|Round) \d+$/.test(stage))) {
        weeks.sort((a, b) => Number(a.split(' ').at(-1)) - Number(b.split(' ').at(-1)));
      }
      const today = new Date().toISOString().slice(0, 10);
      const next = snapshot && season === snapshot.season && fixtures.find(([, fixture]) => fixture.date >= today);
      return {weeks, default: next ? next[0] : weeks.at(-1) || null, notice: editionNotice};
    }
    return {matches: fixtures.filter(([stage]) => stage === week).map(([, fixture]) => fixture), notice: editionNotice};
  }

  return async params => {
    if (!staticSite) {
      const response = await fetch('./api/gameweeks?' + params);
      if (response.ok) return response.json();
      if (response.status !== 404) throw new Error('Could not load gameweeks.');
      staticSite = true;
    }
    return archive(params);
  };
})();
