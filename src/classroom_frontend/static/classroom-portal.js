/* classroom-portal.js — „Mein Unterricht“: getippte Antworten behalten und Code anzeigen.
   Entwürfe liegen nur im sessionStorage dieses Tabs, getrennt nach Person und Auftrag. */
(function () {
  'use strict';
  const PREFIX = 'om-entwurf-';
  function lesen(key) { try { return sessionStorage.getItem(PREFIX + key); } catch (e) { return null; } }
  function schreiben(key, wert) {
    try {
      if (wert) sessionStorage.setItem(PREFIX + key, wert);
      else sessionStorage.removeItem(PREFIX + key);
    } catch (e) { /* Ohne Speicher bleibt nur das Feld selbst. */ }
  }

  for (const erledigt of document.querySelectorAll('[data-abgegeben]')) schreiben(erledigt.dataset.abgegeben, '');
  for (const feld of document.querySelectorAll('textarea[data-entwurf]')) {
    const gemerkt = lesen(feld.dataset.entwurf);
    if (gemerkt && !feld.value) feld.value = gemerkt;
    feld.addEventListener('input', () => schreiben(feld.dataset.entwurf, feld.value));
  }
  for (const datei of document.querySelectorAll('input[type=file][data-limit]')) {
    datei.addEventListener('change', () => {
      const zuGross = datei.files[0] && datei.files[0].size > Number(datei.dataset.limit);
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
