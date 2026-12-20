(() => {
  'use strict';
  const fertig = document.querySelector('[data-geleert]');
  const form = document.querySelector('form[data-korb]');
  const matrixScript = document.querySelector('script[data-url]');
  if (!form && !fertig && !matrixScript) return;   // Seite ohne Korb-Formular (z. B. reine Katalogansicht)
  if (matrixScript && !form && !fertig) { matrixPoll(matrixScript); return; }   // reine Fortschrittsmatrix
  const key = 'classroom-korb:' + (fertig ? fertig.dataset.geleert : form.dataset.korb);
  const hinweis = document.getElementById('korb-hinweis');
  const korb = document.getElementById('korb');
  const felder = ['titel', 'modus', 'tage'];
  let liste = [];
  try {
    if (fertig) return sessionStorage.removeItem(key);
    const daten = JSON.parse(sessionStorage.getItem(key) || '{}');
    liste = daten.liste || [];
    for (const name of felder) if (name in daten) form.elements[name].value = daten[name];
    sessionStorage.setItem(key, JSON.stringify(daten));
  } catch {
    if (hinweis) hinweis.textContent = 'Browserspeicher gesperrt. Bitte vor der Auswahl filtern.';
    return;
  }
  // Karten liegen außerhalb des POST-Formulars (form='auftrag-form'), daher dokumentweit suchen
  const auswahl = [...document.querySelectorAll('input[name=pos]')];
  function speichern() {
    const daten = { liste };
    for (const name of felder) daten[name] = form.elements[name].value;
    try { sessionStorage.setItem(key, JSON.stringify(daten)); }
    catch { hinweis.textContent = 'Speichern fehlgeschlagen. Jetzt nicht filtern.'; }
  }
  function anzeigen() {
    korb.replaceChildren();
    hinweis.textContent = `Übungskorb (${liste.length}) · bleibt beim Filtern in diesem Tab erhalten.`;
    const link = document.querySelector('.korb-link');
    if (link) link.textContent = `Zum Auftrag (${liste.length})`;
    const anzahl = document.getElementById('korb-anzahl');
    if (anzahl) anzahl.textContent = liste.length ? `(${liste.length})` : '';
    const details = document.getElementById('auswahl');
    if (details && liste.length) details.open = true;   // Korb gefüllt -> Panel aufklappen
    const submit = form.querySelector('button[type=submit]');
    if (submit) submit.disabled = !liste.length;
    for (const box of auswahl) box.checked = liste.some(item => item.wert === box.value);
    liste.forEach(({ wert, titel }, index) => {
      const zeile = document.createElement('li');
      zeile.textContent = titel + ' ';
      zeile.append(Object.assign(document.createElement('input'), { type: 'hidden', name: 'pos', value: wert }));
      for (const [label, delta] of [['Nach oben', -1], ['Nach unten', 1], ['Entfernen', 0]]) {
        const ziel = index + delta;
        const knopf = Object.assign(document.createElement('button'), {
          type: 'button', textContent: label, disabled: ziel < 0 || ziel >= liste.length
        });
        knopf.onclick = () => {
          const [item] = liste.splice(index, 1);
          if (delta) liste.splice(ziel, 0, item);
          anzeigen();
        };
        zeile.append(knopf);
      }
      korb.append(zeile);
    });
    speichern();
  }
  for (const box of auswahl) {
    box.removeAttribute('name');
    box.onchange = () => {
      const karte = box.closest('.appkarte');
      const kopf = karte && (karte.querySelector('summary strong') || karte.querySelector('strong'));
      const titel = (kopf ? kopf.textContent + ' · ' : '') + box.closest('label').textContent.trim();
      liste = liste.filter(item => item.wert !== box.value);
      if (box.checked) liste.push({ wert: box.value, titel });
      anzeigen();
    };
  }
  form.addEventListener('input', speichern);
  window.addEventListener('pageshow', event => { if (event.persisted) location.reload(); });
  // Anker #auswahl (z. B. Korb-Link auf dem Smartphone) klappt das Panel auf
  const oeffneAuswahl = () => {
    const details = document.getElementById('auswahl');
    if (details && location.hash === '#auswahl') details.open = true;
  };
  window.addEventListener('hashchange', oeffneAuswahl);
  oeffneAuswahl();
  anzeigen();

  // Auto-Update der Fortschrittsmatrix (nur auf der Detailseite, script[data-url]).
  function matrixPoll(script) {
    const url = script.getAttribute('data-url');
    const body = document.getElementById('matrix-body');
    const ranking = document.getElementById('fehler-ranking');
    const stand = document.getElementById('matrix-stand');
    if (!body || !url) return;
    let fehler = 0;
    function zeilenHtml(daten) {
      if (daten.leer) return "<tr><td colspan='" + daten.n_spalten + "'>Noch keine Teilnahmen.</td></tr>";
      return daten.zeilen.map(z => '<tr>' + z.kopf + z.zellen_html + '</tr>').join('');
    }
    function aktualisieren() {
      fetch(url, { headers: { 'Accept': 'application/json' }, credentials: 'same-origin' })
        .then(res => { if (!res.ok) throw new Error(String(res.status)); return res.json(); })
        .then(daten => {
          fehler = 0;
          body.innerHTML = zeilenHtml(daten);
          if (ranking) ranking.innerHTML = daten.ranking_html
            ? '<h2>Häufige Fehler in den letzten Runden</h2><ul>' + daten.ranking_html + '</ul>' : '';
          if (stand) stand.textContent = 'aktualisiert ' + new Date(daten.ts * 1000).toLocaleTimeString('de-DE');
        })
        .catch(() => {
          fehler++;
          if (stand && fehler >= 3) stand.textContent = 'keine Verbindung — letzter Stand vom Seitenaufruf';
        });
    }
    document.addEventListener('visibilitychange', () => { if (!document.hidden) aktualisieren(); });
    setInterval(aktualisieren, 10000);
  }
})();
