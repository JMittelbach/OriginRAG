const OFFICE_FAMILIES = `Abadi MT Condensed Extra Bold|Abadi MT Condensed Light|Angsana New|Aptos|Aptos Narrow|Arial|Arial Narrow|Arial Rounded MT Bold|Baskerville Old Face|Batang|BatangChe|Bauhaus 93|Bell MT|Bernard MT Condensed|Book Antiqua|Bookman Old Style|Bookshelf Symbol 7|Braggadocio|Britannic Bold|Calibri|Calisto MT|Cambria|Cambria Math|Candara|Century|Century Gothic|Century Schoolbook|Colonna MT|Comic Sans MS|Consolas|Constantia|Cooper Black|Copperplate Gothic Bold|Corbel|Cordia New|CordiaUPC|Curlz MT|David|DengXian|Desdemona|Dotum|DotumChe|Dubai|Edwardian Script ITC|Engravers MT|Eurostile|FangSong|Footlight MT Light|Franklin Gothic Book|Franklin Gothic Demi|Franklin Gothic Demi Cond|Franklin Gothic Heavy|Franklin Gothic Medium|Franklin Gothic Medium Cond|Gabriola|Garamond|Gautami|Gill Sans MT|Gill Sans MT Condensed|Gill Sans MT Ext Condensed Bold|Gill Sans Ultra Bold|Gloucester MT Extra Condensed|Goudy Old Style|Gulim|GulimChe|Gungsuh|GungsuhChe|HGGothicE|HGMaruGothicMPRO|HGMinchoE|HGPGothicE|HGPMinchoE|HGPSoeiKakugothicUB|HGSGothicE|HGSMinchoE|HGSSoeiKakugothicUB|HGSoeiKakugothicUB|Haettenschweiler|Harrington|Imprint MT Shadow|KaiTi|Kartika|Kino MT|Latha|Lucida Blackletter|Lucida Bright|Lucida Calligraphy|Lucida Console|Lucida Fax|Lucida Handwriting|Lucida Sans|Lucida Sans Typewriter|Lucida Sans Unicode|MS Gothic|MS Mincho|MS PGothic|MS PMincho|MS Reference Sans Serif|MS Reference Specialty|MS UI Gothic|MT Extra|Malgun Gothic|Mangal|Marlett|Matura MT Script Capitals|Meiryo|Meiryo UI|Microsoft Himalaya|Microsoft JhengHei|Microsoft New Tai Lue|Microsoft Tai Le|Microsoft YaHei|Microsoft YaHei UI|Microsoft Yi Baiti|MingLiU|MingLiU-ExtB|MingLiU_HKSCS|MingLiU_HKSCS-ExtB|Mistral|Modern No. 20|Mongolian Baiti|Monotype Corsiva|Monotype Sorts|Myanmar Text|NSimSun|News Gothic MT|Nyala|Onyx|PMingLiU|PMingLiU-ExtB|Palatino Linotype|Perpetua|Perpetua Titling MT|Rockwell|Rockwell Condensed|Rockwell Extra Bold|STHupo|STLiti|STXingkai|STXinwei|STZhongsong|Segoe Print|Segoe Script|Segoe UI Historic|Segoe UI Symbol|SimHei|SimSun|SimSun-ExtB|Stencil|Symbol|TH SarabunPSK|Tahoma|Times New Roman|Trebuchet MS|Tunga|Tw Cen MT|Tw Cen MT Condensed|Tw Cen MT Condensed Extra Bold|Verdana|Webdings|Wide Latin|Wingdings|Wingdings 2|Wingdings 3|Yu Gothic|Yu Gothic UI|Yu Mincho`.split('|');

const OTHER_FAMILIES = `American Typewriter|Andale Mono|Apple Chancery|Aptos Display|Aptos Mono|Aptos Serif|Avenir|Avenir Next|Baskerville|Brush Script MT|Charter|Copperplate|Courier|Courier New|Didot|Futura|Geneva|Georgia|Gill Sans|Helvetica|Helvetica Neue|Herculanum|Hoefler Text|Impact|Inter|Liberation Mono|Liberation Sans|Liberation Serif|Menlo|Monaco|Noto Sans|Noto Sans Arabic|Noto Sans CJK SC|Noto Serif|Open Sans|Optima|Palatino|Papyrus|Roboto|Segoe UI|SF Pro Display|SF Pro Text|Source Sans 3|Source Serif 4|Times|Zapfino`.split('|');

export function fontFamilyName(value) {
  if (typeof value !== 'string') return '';
  const name = value.trim().normalize('NFC');
  return name.length <= 100 && !/^(inherit|initial|unset|revert|revert-layer|default)$/i.test(name) &&
    /^[\p{L}\p{N}][\p{L}\p{N}\p{M} ._'\-]*$/u.test(name) ? name : '';
}

export function primaryFontFamily(value) {
  return fontFamilyName(String(value || '').split(',')[0].trim().replace(/^['"]|['"]$/g, ''));
}

const families = new Map([...OFFICE_FAMILIES, ...OTHER_FAMILIES].map(name => [name.toLowerCase(), name]));
const availability = new Map();
let measurement = null;
const sample = 'mmmmmmmmWWlli019漢字あいうابجد';
const baselines = new Map();

export function addFontFamilies(names) {
  for (const candidate of names) {
    const name = fontFamilyName(candidate);
    if (name && families.size < 2000) families.set(name.toLowerCase(), name);
  }
}

export function fontFamilies() {
  return [...families.values()].sort((a, b) => a.localeCompare(b));
}

export function fontAvailable(name) {
  if (!fontFamilyName(name)) return false;
  if (availability.has(name)) return availability.get(name);
  measurement ||= document.createElement('canvas').getContext('2d');
  if (!measurement) return false;
  let found = false;
  for (const fallback of ['monospace', 'serif', 'sans-serif']) {
    if (!baselines.has(fallback)) {
      measurement.font = `72px ${fallback}`;
      baselines.set(fallback, measurement.measureText(sample).width);
    }
    measurement.font = `72px ${JSON.stringify(name)}, ${fallback}`;
    if (Math.abs(measurement.measureText(sample).width - baselines.get(fallback)) > .01) found = true;
  }
  availability.set(name, found);
  return found;
}

export function refreshFontAvailability() {
  availability.clear(); baselines.clear();
}
