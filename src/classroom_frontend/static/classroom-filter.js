/* Filter auf /classroom wirkt direkt: Sobald ein Filterfeld geändert wird, wird das
   Formular abgeschickt (ohne JavaScript genügt der Filtern-Knopf bzw. Enter im Suchfeld). */
(() => {
  'use strict';
  const form = document.querySelector('form.filter');
  if (form) form.addEventListener('change', () => form.submit());
})();
