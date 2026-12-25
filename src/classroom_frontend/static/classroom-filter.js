/* Katalogansicht für Lehrkräfte, Gäste und die Moodle-Auswahl.
   Filtern bleibt Sache des Servers: Bei jeder Änderung wird dieselbe Seite mit neuen
   Parametern geholt und nur Filter, Themenleiste und Karten werden ausgetauscht, damit
   Auswahl und Eingaben erhalten bleiben. Schlägt das fehl, wird das Formular normal
   abgeschickt; ohne JavaScript genügt der Filtern-Knopf.
   Ereignisse an classroom-katalog.js: katalog:neu (Karten ersetzt), katalog:stand (Häkchen gesetzt). */
(() => {
  'use strict';

  function auswahlText(anzahl) {
    return anzahl === 1 ? '1 Übung ausgewählt' : anzahl + ' Übungen ausgewählt';
  }

  function filterAdresse(action, basis, daten) {
    const suche = new URLSearchParams(daten.filter(([, wert]) => wert.trim())).toString();
    return new URL(action, basis).pathname + (suche ? '?' + suche : '');
  }

  if (typeof module !== 'undefined' && module.exports) module.exports = {auswahlText, filterAdresse};
  if (typeof document === 'undefined') return;

  const form = document.querySelector('form.filter');
  const layout = document.querySelector('.katalog-layout');
  if (!form || !layout) return;
  const el = (name, eigenschaften) => Object.assign(document.createElement(name), eigenschaften);
  const karten = () => layout.querySelectorAll('.appkarte');
  const boxen = bereich => [...bereich.querySelectorAll('input[type=checkbox]')];
  document.documentElement.classList.add('js');

  // Moodle-Auswahl: ohne Korb, das Formular schickt die Häkchen direkt. Bereits Gewähltes
  // bleibt auch dann ausgewählt, wenn ein Filter die Karte gerade ausblendet.
  const direkt = document.querySelector('#auftrag-form:not([data-korb])');
  const gewaehlt = new Set();
  function direktStand() {
    if (!direkt) return;
    for (const feld of direkt.querySelectorAll('input[data-verdeckt]')) feld.remove();
    const sichtbar = new Set();
    for (const box of boxen(layout)) { box.checked = gewaehlt.has(box.value); sichtbar.add(box.value); }
    for (const wert of gewaehlt) {
      if (sichtbar.has(wert)) continue;
      const feld = el('input', { type: 'hidden', name: 'pos', value: wert });
      feld.dataset.verdeckt = '';
      direkt.append(feld);
    }
    document.getElementById('auswahl-stand').textContent = auswahlText(gewaehlt.size);
  }

  function stand() {
    for (const karte of karten()) {
      const zahl = boxen(karte).filter(box => box.checked).length;
      let marke = karte.querySelector('.gewaehlt');
      if (zahl && !marke) karte.querySelector('.kartenkopf').append(marke = el('span', { className: 'gewaehlt' }));
      if (marke) { marke.hidden = !zahl; marke.textContent = '✓ ' + zahl + ' ausgewählt'; }
      const knoepfe = karte.querySelectorAll('.modi button');
      karte.querySelectorAll('.modus').forEach((modus, index) => {
        const alle = boxen(modus), an = alle.filter(box => box.checked).length;
        const zaehler = knoepfe[index]?.querySelector('small');
        if (zaehler) {
          zaehler.textContent = an ? '✓ ' + an : modus.querySelectorAll('li').length;
          zaehler.classList.toggle('an', !!an);
        }
        const knopf = modus.querySelector('.alle');
        if (knopf) knopf.textContent = an === alle.length ? 'Alle abwählen' : 'Alle wählen';
      });
    }
  }

  function zeigeModus(karte, nummer) {
    karte.querySelectorAll('.modus').forEach((modus, index) => { modus.hidden = index !== nummer; });
    karte.querySelectorAll('.modi button').forEach((knopf, index) => {
      if (index === nummer) knopf.setAttribute('aria-current', 'true'); else knopf.removeAttribute('aria-current');
    });
  }

  function aufbereiten() {
    for (const karte of karten()) {
      const bereiche = [...karte.querySelectorAll('.modus')];
      if (bereiche.length > 1) {
        const leiste = el('div', { className: 'modi' });
        leiste.setAttribute('role', 'group');
        leiste.setAttribute('aria-label', 'Modus');
        bereiche.forEach((modus, index) => {
          const knopf = el('button', { type: 'button', onclick: () => zeigeModus(karte, index) });
          knopf.append(el('span', { textContent: modus.querySelector('h3').textContent }), el('small'));
          leiste.append(knopf);
        });
        karte.querySelector('.kartenpanel').prepend(leiste);
        zeigeModus(karte, 0);
      }
      for (const modus of bereiche) {
        if (boxen(modus).length < 2) continue;
        const knopf = el('button', { type: 'button', className: 'alle' });
        knopf.onclick = () => {
          const setzen = boxen(modus).some(box => !box.checked);
          for (const box of boxen(modus)) {
            if (box.checked === setzen) continue;
            box.checked = setzen;
            box.dispatchEvent(new Event('change', { bubbles: true }));
          }
        };
        modus.querySelector('h3').after(knopf);
      }
    }
    direktStand();
    stand();
  }

  function adresse() {
    return filterAdresse(form.getAttribute('action'), location.href, [...new FormData(form)]);
  }
  let laufend, zeit, zuletzt = adresse();
  async function laden() {
    clearTimeout(zeit);
    const url = adresse();
    if (url === zuletzt) return;
    zuletzt = url;
    laufend?.abort();
    const abbruch = laufend = new AbortController();
    layout.setAttribute('aria-busy', 'true');
    try {
      const antwort = await fetch(url, { signal: abbruch.signal });
      if (!antwort.ok || antwort.redirected) throw Error();
      const neu = new DOMParser().parseFromString(await antwort.text(), 'text/html');
      if (abbruch.signal.aborted) return;
      const teile = ['.klassenwahl', '.filter-felder', '.themenleiste', '.karten-spalte']
        .map(auswahl => [document.querySelector(auswahl), neu.querySelector(auswahl)]);
      if (teile.some(([, ersatz]) => !ersatz)) throw Error();
      const fokus = document.activeElement;
      const offen = layout.querySelector('.appkarte:has(details[open])');
      const modus = offen?.querySelector('.modus:not([hidden]) h3')?.textContent;
      const rollstand = document.querySelector('.themenleiste').scrollLeft;
      for (const [alt, ersatz] of teile) alt.replaceWith(ersatz);
      document.querySelector('.themenleiste').scrollLeft = rollstand;
      form.querySelector('.filter-anzahl').textContent = neu.querySelector('.filter-anzahl').textContent;
      form.querySelector('.filter-reset')?.remove();
      const reset = neu.querySelector('.filter-reset');
      if (reset) form.querySelector('.filter-anzahl').before(reset);
      aufbereiten();
      const karte = offen && [...karten()].find(k => k.dataset.karte === offen.dataset.karte);
      if (karte) {
        karte.querySelector('details').open = true;
        const nummer = [...karte.querySelectorAll('.modus h3')].findIndex(h => h.textContent === modus);
        if (nummer > 0) zeigeModus(karte, nummer);
      }
      if (fokus?.name && !fokus.isConnected) {
        [...form.elements].find(feld => feld.name === fokus.name && (feld.type !== 'radio' || feld.value === fokus.value))
          ?.focus({ preventScroll: true });
      }
      history.replaceState(null, '', url + location.hash);
      document.dispatchEvent(new CustomEvent('katalog:neu', { detail: neu.getElementById('katalog')?.dataset.katalog }));
      layout.removeAttribute('aria-busy');
    } catch {
      if (!abbruch.signal.aborted) form.submit();
    }
  }

  function thema(wert) {
    const feld = [...form.querySelectorAll('input[name=thema]')].find(radio => radio.value === wert);
    if (feld) feld.checked = true;
  }
  form.addEventListener('submit', event => { event.preventDefault(); laden(); });
  form.addEventListener('change', event => { if (event.target.name !== 'q') laden(); });
  form.addEventListener('input', event => {
    if (event.target.name !== 'q') return;
    thema('');                              // eine neue Suche gilt für alle Themen
    clearTimeout(zeit);
    zeit = setTimeout(laden, 250);
  });
  form.addEventListener('click', event => {
    if (!event.target.closest('.filter-reset') || event.ctrlKey || event.metaKey || event.shiftKey) return;
    event.preventDefault();
    for (const feld of form.elements) {
      if (feld.type === 'radio') feld.checked = !feld.value;
      else if (feld.name && feld.type !== 'hidden') feld.value = '';
    }
    form.elements.q.focus();
    document.dispatchEvent(new Event('katalog:reset'));
    laden();
  });
  document.addEventListener('katalog:alle-themen', () => { thema(''); laden(); });
  layout.addEventListener('change', event => {
    if (!event.target.matches('.appkarte input[type=checkbox]')) return;
    if (direkt) {
      if (event.target.checked) gewaehlt.add(event.target.value); else gewaehlt.delete(event.target.value);
      direktStand();
    }
    stand();
  });
  document.addEventListener('katalog:stand', stand);
  layout.addEventListener('click', event => {
    const kopf = event.target.closest('.appkarte summary');
    // Die geöffnete Karte rückt auf volle Breite; ihren Kopf dabei im Blick behalten.
    if (kopf) setTimeout(() => kopf.scrollIntoView({ block: 'nearest' }));
  });
  if (direkt) for (const box of boxen(layout)) if (box.checked) gewaehlt.add(box.value);
  aufbereiten();
})();
