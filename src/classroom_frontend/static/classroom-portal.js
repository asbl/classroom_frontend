/* classroom-portal.js — „Mein Unterricht“: getippte Antworten behalten und Code anzeigen.
   Entwürfe liegen nur im sessionStorage dieses Tabs, getrennt nach Person und Auftrag. */
(function () {
  'use strict';
  const PREFIX = 'om-entwurf-';

  function leseEntwurf(storage, key) {
    try { return storage ? storage.getItem(PREFIX + key) : null; } catch (e) { return null; }
  }

  function schreibeEntwurf(storage, key, wert) {
    try {
      if (!storage) return;
      if (wert) storage.setItem(PREFIX + key, wert);
      else storage.removeItem(PREFIX + key);
    } catch (e) { /* Ohne Speicher bleibt nur das Feld selbst. */ }
  }

  function dateiZuGross(datei, limit) {
    const file = datei?.files?.[0];
    return !!file && file.size > Number(limit);
  }

  if (typeof module !== 'undefined' && module.exports) {
    module.exports = {leseEntwurf, schreibeEntwurf, dateiZuGross};
  }
  if (typeof document === 'undefined') return;

  function speicher() { try { return sessionStorage; } catch (e) { return null; } }
  function lesen(key) { return leseEntwurf(speicher(), key); }
  function schreiben(key, wert) { schreibeEntwurf(speicher(), key, wert); }

  for (const erledigt of document.querySelectorAll('[data-abgegeben]')) schreiben(erledigt.dataset.abgegeben, '');
  for (const feld of document.querySelectorAll('textarea[data-entwurf]')) {
    const gemerkt = lesen(feld.dataset.entwurf);
    if (gemerkt && !feld.value) feld.value = gemerkt;
    feld.addEventListener('input', () => schreiben(feld.dataset.entwurf, feld.value));
  }
  for (const datei of document.querySelectorAll('input[type=file][data-limit]')) {
    datei.addEventListener('change', () => {
      const zuGross = dateiZuGross(datei, datei.dataset.limit);
      datei.setCustomValidity(zuGross ? 'Die Datei ist zu groß. Erlaubt sind höchstens 5 MiB.' : '');
      if (zuGross) datei.reportValidity();
    });
  }
  // Wer sich abmeldet, hinterlässt auf gemeinsam genutzten Geräten nichts.
  document.querySelector('[data-abmelden]')?.addEventListener('submit', () => {
    try {
      Object.keys(sessionStorage).filter(key => key.startsWith(PREFIX)).forEach(key => sessionStorage.removeItem(key));
    } catch (e) { /* nichts gespeichert */ }
  });

  const zeigen = document.querySelector('.code-zeigen'), code = document.getElementById('portal-code');
  if (zeigen && code) {
    zeigen.hidden = false;
    zeigen.querySelector('input').addEventListener('change', event => {
      code.type = event.target.checked ? 'text' : 'password';
    });
  }
})();
