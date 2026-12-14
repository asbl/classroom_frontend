(() => {
  'use strict';
  const fertig = document.querySelector('[data-geleert]');
  const form = document.querySelector('form[data-korb]');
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
  const auswahl = [...form.querySelectorAll('input[name=pos]')];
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
  anzeigen();
})();
