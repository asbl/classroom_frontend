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
  const symbole = {
    hoch: '<svg viewBox="0 0 16 16" aria-hidden="true" focusable="false"><path d="M8 13V3M3.5 7.5 8 3l4.5 4.5" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg>',
    runter: '<svg viewBox="0 0 16 16" aria-hidden="true" focusable="false"><path d="M8 3v10M3.5 8.5 8 13l4.5-4.5" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg>',
    entfernen: '<svg viewBox="0 0 16 16" aria-hidden="true" focusable="false"><path d="m4 4 8 8M12 4l-8 8" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/></svg>'
  };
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
  const auswahl = () => document.querySelectorAll('.appkarte input[type=checkbox]');
  const max = Number(form.dataset.max) || 0;
  function speichern() {
    const daten = { liste };
    for (const name of felder) daten[name] = form.elements[name].value;
    try { sessionStorage.setItem(key, JSON.stringify(daten)); }
    catch { hinweis.textContent = 'Speichern fehlgeschlagen. Jetzt nicht filtern.'; }
  }
  function anzeigen() {
    korb.replaceChildren();
    hinweis.textContent = liste.length
      ? `${liste.length} ${liste.length === 1 ? 'Übung' : 'Übungen'} ausgewählt`
      : 'Übungen im Katalog auswählen.';
    const anzahl = document.getElementById('korb-anzahl');
    if (anzahl) anzahl.textContent = liste.length ? String(liste.length) : '';
    const kurz = document.getElementById('korb-kurz');
    if (kurz) kurz.textContent = [...new Set(liste.map(item => item.titel.split(' · ').slice(0, 2).join(' · ')))].join(', ') ||
      'Karte öffnen und Übungen auswählen.';
    const submit = form.querySelector('button[type=submit]');
    if (submit) submit.disabled = !liste.length;
    for (const box of auswahl()) box.checked = liste.some(item => item.wert === box.value);
    document.dispatchEvent(new Event('katalog:stand'));
    liste.forEach(({ wert, titel }, index) => {
      const zeile = document.createElement('li');
      const nummer = Object.assign(document.createElement('span'), {
        className: 'korb-nummer', textContent: String(index + 1)
      });
      const titelElement = Object.assign(document.createElement('span'), {
        className: 'korb-titel', textContent: titel, title: titel
      });
      const aktionen = Object.assign(document.createElement('span'), { className: 'korb-aktionen' });
      zeile.append(nummer, titelElement, aktionen);
      zeile.append(Object.assign(document.createElement('input'), { type: 'hidden', name: 'pos', value: wert }));
      for (const [aktion, label, delta] of [['hoch', 'Nach oben', -1], ['runter', 'Nach unten', 1], ['entfernen', 'Entfernen', 0]]) {
        const ziel = index + delta;
        const knopf = Object.assign(document.createElement('button'), {
          type: 'button', title: label, disabled: delta !== 0 && (ziel < 0 || ziel >= liste.length)
        });
        knopf.setAttribute('aria-label', label);
        knopf.dataset.aktion = aktion;
        knopf.innerHTML = symbole[aktion];
        knopf.onclick = () => {
          const [item] = liste.splice(index, 1);
          if (delta) liste.splice(ziel, 0, item);
          anzeigen();
        };
        aktionen.append(knopf);
      }
      korb.append(zeile);
    });
    speichern();
  }
  // Nur der Korb wird abgeschickt, nicht zusätzlich die Häkchen auf den Karten
  const entkoppeln = () => { for (const box of auswahl()) box.removeAttribute('name'); };
  entkoppeln();
  document.addEventListener('katalog:neu', () => { entkoppeln(); anzeigen(); });
  document.addEventListener('change', event => {
    const box = event.target;
    if (!box.matches('.appkarte input[type=checkbox]')) return;
    const vorher = liste.length;
    liste = liste.filter(item => item.wert !== box.value);
    const voll = box.checked && max && liste.length >= max;
    if (box.checked && !voll) {
      const praefix = box.closest('[data-titel]')?.dataset.titel;
      liste.push({ wert: box.value, titel: (praefix ? praefix + ' · ' : '') + box.closest('label').textContent.trim() });
    }
    if (voll || liste.length !== vorher) anzeigen();
    if (voll) document.getElementById('korb-kurz').textContent = `Ein Auftrag fasst höchstens ${max} Übungen.`;
  });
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
