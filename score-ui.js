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
function teamMark(name){
  const mark=document.createElement('span');
  mark.className='crest';
  mark.setAttribute('aria-hidden','true');
  const words=name.split(/\s+/).filter(w=>!['FC','CF','AC'].includes(w));
  mark.textContent=(words.length>1?words[0][0]+words[1][0]:name.slice(0,2)).toUpperCase();
  let hue=0;
  for(const letter of name)hue=(hue*31+letter.codePointAt(0))%360;
  mark.style.setProperty('--hue',hue);
  return mark;
}
