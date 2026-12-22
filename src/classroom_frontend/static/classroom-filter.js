/* Filter auf /classroom wirken direkt: Sobald ein Filterfeld geändert wird, wird das
   jeweilige Formular abgeschickt (ohne JavaScript genügt der Filtern-Knopf bzw. Enter
   im Suchfeld). Leere Felder werden vor dem Absenden deaktiviert, damit die URL sauber
   bleibt. Es kann mehrere Filterformulare geben (oben und in der Seitenleiste). */
(() => {
  'use strict';
  const ohneLeere = (form) => {
    for (const feld of form.elements) {
      if (feld.name && !feld.value && feld.type !== 'submit' && feld.type !== 'button') feld.disabled = true;
    }
  };
  for (const form of document.querySelectorAll('form.filter')) {
    form.addEventListener('change', () => { ohneLeere(form); form.submit(); });
    form.addEventListener('submit', () => ohneLeere(form));
  }
})();
