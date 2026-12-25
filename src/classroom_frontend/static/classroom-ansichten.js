(() => {
  'use strict';

  function auswahlText(anzahl) {
    return anzahl + (anzahl === 1 ? ' Übung' : ' Übungen') + ' ausgewählt';
  }

  function titelFehler(titel, laenge, max) {
    return titel.length + (laenge ? laenge + 3 : 0) > max ? 'Bitte den Titel kürzen.' : '';
  }

  if (typeof module !== 'undefined' && module.exports) module.exports = {auswahlText, titelFehler};
  if (typeof document === 'undefined') return;

  const id = name => document.getElementById(name);
  if (document.querySelector('.cockpit')) {
    function aufklappen() {
      const ziel = id(location.hash.slice(1));
      if (!ziel?.matches('details.profil')) return;
      for (let el = ziel; el; el = el.parentElement) if (el.matches('details')) el.open = true;
      ziel.scrollIntoView({block:'start'});
    }
    window.addEventListener('hashchange', aufklappen);
    aufklappen();
    return;
  }
  const editor = id('view-rules');
  const plan = document.querySelector('.plan');
  if (plan) {
    fetch('/classroom/zuletzt/' + plan.dataset.ansicht, {method:'POST'}).catch(() => {});
    const springen = () => {
      if (!location.hash.startsWith('#uebung-')) return;
      const ziel = [...plan.querySelectorAll('[data-anker]')].find(el => el.dataset.anker === location.hash.slice(1));
      if (!ziel) return;
      for (let el = ziel.parentElement; el; el = el.parentElement) {
        if (el.matches('details')) el.open = true;
      }
      ziel.scrollIntoView({ block: 'center' });
      ziel.querySelector('input').focus({ preventScroll: true });
    };
    window.addEventListener('hashchange', springen);
    requestAnimationFrame(springen);
  }
  // Die Schülervorschau lädt ausschließlich die vorhandene, gefilterte Ansicht.
  const blick = id('schuelerblick');
  if (blick) {
    const vorbereitung = id('vorbereitung');
    const frame = blick.querySelector('iframe');
    const link = plan.querySelector('.ansicht-kopf a[href$="/vorschau"]');
    const wechsel = document.createElement('button');
    wechsel.type = 'button';
    wechsel.className = 'knopf';
    wechsel.textContent = 'Schülervorschau';
    wechsel.setAttribute('aria-controls', blick.id);
    wechsel.setAttribute('aria-expanded', 'false');
    link.before(wechsel);
    link.textContent = 'In neuem Tab öffnen ↗';
    blick.prepend(link);
    function uebertragen(von, nach) {
      if (!von || !nach) return;
      const zeilen = root => [...root.querySelectorAll('details.zeile, details.nr-zeile')];
      const quelle = zeilen(von);
      zeilen(nach).forEach((row, i) => {
        if (quelle[i]) row.open = quelle[i].open;
      });
    }
    frame.onload = () => uebertragen(vorbereitung, frame.contentDocument);
    wechsel.onclick = () => {
      const zeigen = blick.hidden;
      if (!frame.hasAttribute('src')) frame.src = frame.dataset.src;
      else if (zeigen) uebertragen(vorbereitung, frame.contentDocument);
      else uebertragen(frame.contentDocument, vorbereitung);
      blick.hidden = !zeigen;
      vorbereitung.hidden = zeigen;
      wechsel.textContent = zeigen ? 'Zurück zur Planung' : 'Schülervorschau';
      wechsel.setAttribute('aria-expanded', String(zeigen));
    };
  }
  const suche = document.querySelector('[data-suche]');
  if (suche) {
    const groups = [...document.querySelectorAll(suche.dataset.suche)];
    let offen = groups.filter(d => d.open);
    const alleStunden = document.querySelector('[data-alle]');
    const sichtbar = () => groups.filter(row => !row.hidden);
    function beschriften() {
      if (!alleStunden) return;
      const rows = sichtbar();
      alleStunden.hidden = !rows.length;
      alleStunden.textContent = rows.every(row => row.open) ? 'Alle schließen' : 'Alle öffnen';
    }
    if (alleStunden) {
      alleStunden.onclick = () => {
        const rows = sichtbar();
        const open = !rows.every(row => row.open);
        for (const row of rows) row.open = open;
      };
      let geplant = false;
      for (const group of groups) group.addEventListener('toggle', () => {
        if (geplant) return;
        geplant = true;
        requestAnimationFrame(() => { geplant = false; beschriften(); });
      });
    }
    let gesucht = false;
    function suchen() {
      const q = suche.value.trim().toLocaleLowerCase('de');
      if (q && !gesucht) offen = groups.filter(row => row.open);
      gesucht = Boolean(q);
      const passt = el => el.textContent.toLocaleLowerCase('de').includes(q);
      let count = 0;
      for (const group of groups) {
        const alle = passt(group.querySelector('summary'));
        const rows = [...group.querySelectorAll(editor ? 'label' : '.spalten, fieldset li, .lesefassungen')];
        for (const row of rows) {
          const treffer = alle || passt(editor ? row.querySelector('span') : row);
          if (editor) row.hidden = !treffer;
          if (treffer) count++;
        }
        group.hidden = !alle && !rows.some(row => passt(editor ? row.querySelector('span') : row));
        group.open = q ? !group.hidden : offen.includes(group);
      }
      beschriften();
      document.querySelector('.suchleer').hidden = groups.some(group => !group.hidden);
      if (editor) {
        id('sammeln').textContent = 'Auf ' + count + ' Treffer anwenden';
        id('sammeln').disabled = count === 0;
      }
    }
    suche.oninput = suchen;
    suche.onkeydown = event => { if (event.key === 'Enter') event.preventDefault(); };
    suchen();
  }
  for (const button of document.querySelectorAll('[data-kopieren]')) {
    button.hidden = false;
    button.onclick = async () => {
      const url = button.dataset.kopieren;
      const input = url ? null : button.closest('details').querySelector('input');
      try {
        await navigator.clipboard.writeText(url || input.value);
        button.textContent = 'Link kopiert ✓';
      } catch {
        if (url) {
          prompt('Link zum Kopieren:', url);
          return;
        }
        input.select();
        button.textContent = 'Markiert – bitte selbst kopieren';
      }
    };
  }
  for (const form of document.querySelectorAll('.stundenwahl')) {
    const wahl = form.elements.lerngruppe;
    const link = form.closest('.einheit, .zeile')?.querySelector('.begleiten');
    if (wahl && link) {
      const ziel = new URL(link.href);
      function aktualisiereLink() {
        if (wahl.value) ziel.searchParams.set('lerngruppe', wahl.value);
        else ziel.searchParams.delete('lerngruppe');
        link.href = ziel.href;
      }
      wahl.addEventListener('change', aktualisiereLink);
      aktualisiereLink();
    }
    const submit = form.querySelector('[data-limit]');
    if (!submit) continue;
    if (wahl && id('zuweisung')) {
      const ziel = document.createElement('div');
      form.querySelector('.plan-form').after(ziel);
      function zuweisung() {
        for (const feld of ziel.children) feld.hidden = feld.disabled = feld.dataset.gruppeId !== wahl.value;
        if (!wahl.value || ziel.querySelector(':not([disabled])[data-gruppe-id]')) return;
        const quelle = [...id('zuweisung').content.children].find(f => f.dataset.gruppeId === wahl.value);
        if (!quelle) return;
        const feld = quelle.cloneNode(true);
        feld.hidden = feld.disabled = false;
        ziel.append(feld);
      }
      wahl.addEventListener('change', zuweisung);
      zuweisung();
    }
    const boxes = root => [...root.querySelectorAll('[name=pos]')];
    const nummern = [];
    for (const row of form.querySelectorAll('.nr-zeile')) {
      const felder = boxes(row);
      if (!felder.length) continue;
      const wahl = document.createElement('input');
      wahl.type = 'checkbox';
      const name = [...row.querySelector('.nr-titel').children].map(el => el.textContent).join(' ');
      wahl.setAttribute('aria-label', name + ' – alle verfügbaren Stufen');
      const wrap = document.createElement('div');
      wrap.className = 'nummernwahl';
      row.before(wrap);
      wrap.append(row, wahl);
      wahl.oninput = () => {
        for (const feld of felder) feld.checked = wahl.checked;
      };
      nummern.push({wahl, felder});
    }
    const titel = form.elements.titel;
    const gruppe = form.elements.gruppe;
    const max = titel.maxLength;
    try {
      gruppe.value = sessionStorage.getItem('classroom-gruppe:' + form.closest('.plan').dataset.owner) || '';
    } catch { /* Ohne gespeicherte Gruppenauswahl arbeiten. */ }
    function update() {
      const n = new Set(boxes(form).filter(b => b.checked).map(b => b.value)).size;
      for (const {wahl, felder} of nummern) {
        wahl.checked = felder.every(box => box.checked);
        wahl.indeterminate = !wahl.checked && felder.some(box => box.checked);
      }
      const anzahl = form.querySelector('output');
      if (anzahl) anzahl.textContent = auswahlText(n);
      submit.disabled = !n || n > Number(submit.dataset.limit);
      submit.textContent = n > Number(submit.dataset.limit) ? 'Maximal ' + submit.dataset.limit + ' Übungen wählen' :
        n ? 'Auftrag mit ' + n + (n === 1 ? ' Übung' : ' Übungen') + ' erstellen' : 'Bitte Übungen auswählen';
      gruppe.disabled = form.elements.modus.disabled = Boolean(wahl?.value);
      if (wahl?.value) form.elements.modus.value = 'code';
      const laenge = wahl?.value ? wahl.selectedOptions[0].text.length : gruppe.value.trim().length;
      titel.setCustomValidity(titelFehler(titel.value, laenge, max));
      for (const button of form.querySelectorAll('.auswahl-wechsel')) {
        const alle = boxes(button.closest('fieldset') || form).every(b => b.checked);
        button.textContent = alle ? 'Auswahl aufheben' : 'Alle auswählen';
      }
    }
    for (const button of form.querySelectorAll('.auswahl-wechsel')) {
      button.onclick = () => {
        const gruppe = boxes(button.closest('fieldset') || form);
        const wert = !gruppe.every(b => b.checked);
        for (const box of gruppe) box.checked = wert;
        update();
      };
    }
    const stufenwahl = form.querySelector('.stufenwahl');
    if (stufenwahl) stufenwahl.onchange = () => {
      for (const box of boxes(form)) box.checked = !stufenwahl.value || box.dataset.stufe === stufenwahl.value;
      update();
    };
    form.oninput = update;
    update();
  }
  if (!editor) return;
  id('editor-auswahl').hidden = false;
  const draft = 'classroom-entwurf-' + editor.dataset.key;
  const status = id('entwurf-stand');
  const controls = [...editor.querySelectorAll('select[name],input[type=checkbox][name]')];
  const lesen = feld => feld.type === 'checkbox' ? feld.checked : feld.value;
  const initial = controls.map(lesen);
  function aktualisieren() {
    const n = controls.filter((feld, i) => lesen(feld) !== initial[i]).length;
    status.textContent = n ? n + ' Änderungen in der Vorschau' : 'Gespeicherte Auswahl';
    editor.requestSubmit();
  }
  editor.addEventListener('change', event => {
    if (event.target.name) aktualisieren();
  });
  id('sammeln').onclick = () => {
    for (const feld of editor.querySelectorAll('.view-items details:not([hidden]) label:not([hidden]) select')) {
      feld.value = id('sammelwert').value;
    }
    aktualisieren();
  };
  id('entwurf').hidden = false;
  try {
    id('entwurf-laden').hidden = !sessionStorage.getItem(draft);
  } catch { id('entwurf-sichern').disabled = true; status.textContent = 'Tabspeicher nicht verfügbar.'; }
  id('entwurf-sichern').onclick = () => {
    try {
      sessionStorage.setItem(draft, JSON.stringify(Object.fromEntries(controls.map(f => [f.name, lesen(f)]))));
      id('entwurf-laden').hidden = false;
      status.textContent = 'Entwurf in diesem Tab gesichert. Die Veröffentlichung bleibt unverändert.';
    } catch { status.textContent = 'Entwurf konnte nicht gesichert werden.'; }
  };
  id('entwurf-laden').onclick = () => {
    const daten = JSON.parse(sessionStorage.getItem(draft) || '{}');
    for (const feld of controls) {
      if (!(feld.name in daten)) continue;
      if (feld.type === 'checkbox') feld.checked = daten[feld.name];
      else feld.value = daten[feld.name];
    }
    aktualisieren();
  };
})();
