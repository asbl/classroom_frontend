(() => {
  'use strict';

  function verschieben(liste, index, delta) {
    const kopie = liste.slice();
    const [item] = kopie.splice(index, 1);
    if (delta) kopie.splice(index + delta, 0, item);
    return kopie;
  }

  function katalogSichtbar(filter, werte, favoriten, zuletzt) {
    if (filter === 'favoriten') return werte.some(wert => favoriten.has(wert));
    if (filter === 'zuletzt') return werte.some(wert => zuletzt.has(wert));
    return true;
  }

  function dauerText(sekunden) {
    return 'Pro Runde ca. ' + (sekunden < 60 ? sekunden + ' s' : Math.round(sekunden / 60) + ' min');
  }

  if (typeof module !== 'undefined' && module.exports) {
    module.exports = {verschieben, katalogSichtbar, dauerText};
  }
  if (typeof document === 'undefined') return;

  const byId = id => document.getElementById(id);
  if (byId('beamer')) beamer(byId('beamer'));
  if (byId('auftraege') && byId('suche')) dashboard();
  const fertig = document.querySelector('[data-geleert]');
  const form = document.querySelector('form[data-korb]');
  const matrixScript = document.querySelector('script[data-url]');
  if (!form && !fertig && !matrixScript) return;   // Seite ohne Korb-Formular (z. B. reine Katalogansicht)
  if (matrixScript && !form && !fertig) { matrixPoll(matrixScript); return; }   // reine Fortschrittsmatrix
  const key = 'classroom-korb:' + (fertig ? fertig.dataset.geleert : form.dataset.korb);
  const hinweis = document.getElementById('korb-hinweis');
  const korb = document.getElementById('korb');
  const felder = ['titel', 'modus', 'tage', 'gruppe', 'lerngruppe'].filter(name => form?.elements[name]);
  const symbole = {
    hoch: '<svg viewBox="0 0 16 16" aria-hidden="true" focusable="false"><path d="M8 13V3M3.5 7.5 8 3l4.5 4.5" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg>',
    runter: '<svg viewBox="0 0 16 16" aria-hidden="true" focusable="false"><path d="M8 3v10M3.5 8.5 8 13l4.5-4.5" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg>',
    entfernen: '<svg viewBox="0 0 16 16" aria-hidden="true" focusable="false"><path d="m4 4 8 8M12 4l-8 8" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/></svg>'
  };
  const katalogDaten = JSON.parse(byId('katalog')?.dataset.katalog || '{}');
  if (form && byId('sammlung')) katalog(katalogDaten);
  let liste = [];
  let kurs;
  try {
    if (fertig) return sessionStorage.removeItem(key);
    let daten = {};
    try { daten = JSON.parse(sessionStorage.getItem(key) || '{}') || {}; }
    catch { /* Auch ohne Browserspeicher die serverseitige Gruppenauswahl verwenden. */ }
    if (katalogDaten.kopie) {
      if (!daten.liste?.length || confirm('Aktuelle Auswahl durch die Kopie ersetzen?')) {
        daten = katalogDaten.kopie;
        daten.ausgabe = katalogDaten.vorlage;
      }
      history.replaceState(null, '', '/classroom?neu=1#auswahl');
    }
    if (katalogDaten.kapitel) {
      if (!daten.liste?.length || confirm('Für dieses Kapitel einen neuen Auftrag beginnen und die Auswahl ersetzen?')) {
        daten = { titel: katalogDaten.kapitel, kurs: katalogDaten.kurs, lerngruppe: katalogDaten.lerngruppe || '' };
      }
      history.replaceState(null, '', '/classroom?neu=1#katalog');
    }
    if (felder.includes('gruppe') && !('gruppe' in daten)) {
      try { daten.gruppe = sessionStorage.getItem('classroom-gruppe:' + form.dataset.korb) || ''; }
      catch { daten.gruppe = ''; }
    }
    if (katalogDaten.lerngruppe && !katalogDaten.kapitel && !katalogDaten.kopie) {
      daten.lerngruppe = katalogDaten.lerngruppe;
      history.replaceState(null, '', '/classroom?neu=1#katalog');
    }
    liste = daten.liste || [];
    kurs = daten.kurs;
    if (kurs) {
      const info = document.createElement('p');
      const feld = document.createElement('input');
      feld.type = 'hidden';
      feld.name = 'begleitkurs';
      feld.value = kurs.id;
      const loesen = document.createElement('button');
      loesen.type = 'button';
      loesen.textContent = 'Zuordnung entfernen';
      loesen.onclick = () => { kurs = undefined; info.remove(); speichern(); };
      info.append('Begleitauftrag · ' + kurs.name + ' ', feld, loesen);
      form.prepend(info);
    }
    for (const name of felder) if (name in daten) form.elements[name].value = daten[name];
    const wahl = form.elements.lerngruppe;
    if (daten.lerngruppe && !wahl?.value) {
      const warnung = document.createElement('p');
      warnung.setAttribute('role', 'alert');
      warnung.textContent = 'Gespeicherte Lerngruppe nicht mehr verfügbar. Bitte den Zugang neu wählen.';
      hinweis.after(warnung);
      const feld = wahl || form.elements.modus;
      feld.selectedIndex = -1;
      feld.required = true;
      feld.addEventListener('change', () => {
        feld.required = false;
        warnung.remove();
      }, { once: true });
    }
    function zugang() {
      if (!wahl) return;
      form.elements.gruppe.disabled = form.elements.modus.disabled = Boolean(wahl.value);
      if (wahl.value) form.elements.modus.value = 'code';
      for (const block of form.querySelectorAll('[data-gruppe-id]')) {
        block.disabled = block.hidden = block.dataset.gruppeId !== wahl.value;
      }
    }
    wahl?.addEventListener('input', zugang);
    zugang();
    const block = form.querySelector('fieldset[data-gruppe-id]:not(:disabled)');
    if (block && daten.ausgabe) {
      const a = daten.ausgabe;
      block.querySelector('[name=niveau]').value = a.niveau || '';
      block.querySelector('[name=datei]').checked = !!a.datei;
      block.querySelector('[name=aufgabe]').value = a.aufgabe || '';
      block.querySelector('[name=faellig]').value = a.faellig || '';
      const boxes = [...block.querySelectorAll('[name=ziel]')];
      boxes.forEach(box => box.checked = a.ziel.includes(box.value));
      if (a.ziel.length || a.teilgruppe) block.querySelector('details').open = true;
      if (a.teilgruppe && !boxes.some(box => box.checked)) {
        wahl.setCustomValidity('Die bisherige Teilgruppe fehlt. Bitte eine neue Auswahl treffen.');
        form.addEventListener('change', ev => {
          if (['lerngruppe', 'ziel'].includes(ev.target.name)) wahl.setCustomValidity('');
        });
      }
    }
    if (block && katalogDaten.ziel) { // aus „Diagnose & Förderung“: Kinder mit Bedarf
      block.querySelectorAll('[name=ziel]').forEach(box => box.checked = katalogDaten.ziel.includes(box.value));
      block.querySelector('[name=portal]').checked = true;
      block.querySelector('details').open = true;
      block.querySelector('[name=niveau]').value = 'Förderung';
      daten.ausgabe = { ...daten.ausgabe, ziel: katalogDaten.ziel, niveau: 'Förderung', portal: true, teilgruppe: true };
    }
    try { sessionStorage.setItem(key, JSON.stringify(daten)); }
    catch { /* Der Korb bleibt im Arbeitsspeicher. */ }
  } catch {
    if (hinweis) hinweis.textContent = 'Browserspeicher gesperrt. Bitte vor der Auswahl filtern.';
    return;
  }
  // Karten liegen außerhalb des POST-Formulars (form='auftrag-form'), daher dokumentweit suchen
  const auswahl = () => document.querySelectorAll('.appkarte input[type=checkbox]');
  const max = Number(form.dataset.max) || 0;
  function speichern() {
    const daten = { liste, kurs };
    for (const name of felder) daten[name] = form.elements[name].value;
    const block = form.querySelector('fieldset[data-gruppe-id]:not(:disabled)');
    if (block) {
      const ziel = [...block.querySelectorAll('[name=ziel]:checked')].map(box => box.value);
      daten.ausgabe = { ziel, niveau: block.querySelector('[name=niveau]').value, teilgruppe: !!ziel.length || !form.elements.lerngruppe.validity.valid,
        datei: block.querySelector('[name=datei]').checked,
        aufgabe: block.querySelector('[name=aufgabe]').value,
        faellig: block.querySelector('[name=faellig]').value };
    }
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
          liste = verschieben(liste, index, delta);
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

  function beamer(section) {
    const button = byId('kopieren');
    button.onclick = async () => {
      const code = section.querySelector('code');
      try {
        await navigator.clipboard.writeText(code.textContent);
        button.textContent = 'Kopiert ✓';
      } catch {
        window.getSelection().selectAllChildren(code);
        button.textContent = 'Markiert – bitte selbst kopieren';
      }
    };
    const voll = byId('vollbild');
    voll.onclick = async () => {
      if (document.fullscreenElement) return document.exitFullscreen();
      try { await section.requestFullscreen(); }
      catch { section.classList.toggle('gross'); }
      voll.textContent = section.classList.contains('gross') || document.fullscreenElement ? 'Verkleinern' : 'Vollbild';
    };
    document.addEventListener('fullscreenchange', () => {
      voll.textContent = document.fullscreenElement ? 'Verkleinern' : 'Vollbild';
    });
    async function anzahl() {
      if (document.hidden) return;
      try {
        const res = await fetch(section.dataset.count, { cache: 'no-store' });
        if (!res.ok) throw Error();
        byId('anzahl').textContent = (await res.json()).anzahl + ' beigetreten';
      } catch { byId('anzahl').textContent = 'Teilnehmerzahl momentan nicht verfügbar'; }
    }
    anzahl();
    setInterval(anzahl, 10000);
  }

  function dashboard() {
    const body = document.querySelector('#auftraege tbody');
    const rows = [...body.rows];
    const gruppe = byId('gruppen');
    const links = [...document.querySelectorAll('.startlink[data-ansicht]')];
    const zuordnung = new Map();
    const gruppen = new Set([...gruppe.options].map(opt => opt.value));
    for (const link of links) {
      try {
        const werte = JSON.parse(link.dataset.gruppen);
        if (!Array.isArray(werte)) continue;
        zuordnung.set(link, werte);
        for (const wert of werte) {
          if (gruppen.has(wert)) continue;
          gruppe.add(new Option(wert, wert));
          byId('gruppenliste').append(new Option(wert, wert));
          gruppen.add(wert);
        }
      } catch { /* Ohne Zuordnungen fortfahren. */ }
    }
    const suche = byId('suche'), laufzeit = byId('laufzeit'), sort = byId('sortierung');
    function update() {
      for (const link of links) {
        link.hidden = Boolean(gruppe.value && !zuordnung.get(link)?.includes(gruppe.value));
      }
      for (const section of document.querySelectorAll('.startkarten section')) {
        const leer = section.querySelector('.ohne-zuordnung');
        if (leer) leer.hidden = !!section.querySelector('.startlink:not([hidden])');
      }
      const liste = [...rows];
      if (sort.value === 'ende') liste.sort((a,b) => a.dataset.ende.localeCompare(b.dataset.ende));
      if (sort.value === 'titel') liste.sort((a,b) => a.cells[0].textContent.localeCompare(b.cells[0].textContent, 'de'));
      for (const row of liste) {
        row.hidden = (gruppe.value && gruppe.value !== row.dataset.gruppe) || (laufzeit.value && laufzeit.value !== row.dataset.aktiv) ||
          !row.cells[0].textContent.toLowerCase().includes(suche.value.trim().toLowerCase());
      }
      body.replaceChildren(...liste);
      byId('leer').hidden = liste.some(r => !r.hidden);
    }
    const gruppenKey = 'classroom-gruppe:' + byId('auftraege').dataset.owner;
    try {
      gruppe.value = sessionStorage.getItem(gruppenKey) || '';
      if (gruppe.selectedIndex < 0) gruppe.selectedIndex = 0;
    } catch { /* Lokale Auswahl verwenden. */ }
    gruppe.onchange = () => {
      try { sessionStorage.setItem(gruppenKey, gruppe.value); } catch { /* Tab ohne Speicher. */ }
      const feld = byId('auftrag-form')?.elements.gruppe;
      if (feld && !byId('korb').children.length) {
        feld.value = gruppe.value;
        feld.dispatchEvent(new Event('input', { bubbles: true }));
      }
      update();
    };
    suche.oninput = laufzeit.onchange = sort.onchange = update;
    update();
  }

  function katalog(daten) {
    const name = 'classroom-favoriten:' + form.dataset.korb;
    const server = Array.isArray(daten.favoriten);
    const fav = new Set(daten.favoriten || []);
    if (server) byId('favoriten-hinweis').textContent = 'Favoriten sind auf allen Geräten verfügbar.';
    try { if (!server) for (const wert of JSON.parse(localStorage.getItem(name) || '[]')) fav.add(wert); }
    catch { byId('favoriten-hinweis').textContent = 'Favoriten nur auf dieser Seite verfügbar.'; }
    const filter = byId('sammlung');
    const dialog = byId('vorschau');
    // Der Sofortfilter ersetzt die Karten, deshalb werden sie nach jedem Austausch neu aufbereitet.
    let cards = [], zuletzt = new Set(daten.zuletzt);
    const werte = card => [...card.querySelectorAll('input[type=checkbox]')].map(box => box.value);
    function filtern() {
      for (const card of cards) {
        card.hidden = !katalogSichtbar(filter.value, werte(card), fav, zuletzt);
      }
      for (const thema of document.querySelectorAll('#katalog .themenblock')) {
        thema.hidden = !thema.querySelector('.appkarte:not([hidden])');
      }
      byId('keine-karten').hidden = !filter.value || cards.some(c => !c.hidden);
    }
    function vorschau(link) {
      const url = new URL(link.href);
      if (url.origin !== location.origin) return;
      link.onclick = event => {
        if (event.ctrlKey || event.metaKey || event.shiftKey) return;
        event.preventDefault();
        const frame = document.createElement('iframe');
        frame.title = 'Übung ausprobieren';
        frame.src = url.href;
        dialog.append(frame);
        dialog.addEventListener('close', () => frame.remove(), { once: true });
        dialog.showModal();
      };
      link.textContent = 'Vorschau';
      const sekunden = daten.dauer?.[link.previousElementSibling?.querySelector('input')?.value];
      if (sekunden) {
        const dauer = document.createElement('small');
        dauer.className = 'dauer';
        dauer.textContent = dauerText(sekunden);
        dauer.title = 'Median der letzten Runden deiner Teilnahmen';
        link.after(dauer);
      }
    }
    function merkknopf(card) {
      if (!werte(card).length) return;
      const button = Object.assign(document.createElement('button'), { type: 'button', className: 'favorit' });
      const gemerkt = () => werte(card).filter(w => fav.has(w));
      function markieren() {
        button.textContent = gemerkt().length ? '★ Favorit' : '☆ Merken';
        button.setAttribute('aria-pressed', gemerkt().length > 0);
      }
      button.onclick = async () => {
        const vorhanden = gemerkt();
        const aktiv = !vorhanden.length;
        button.disabled = true;
        try {
          for (const wert of aktiv ? werte(card).slice(0, 1) : vorhanden) {
            if (server) {
              const res = await fetch('/classroom/favorit', { method: 'POST',
                body: new URLSearchParams({ wert, aktiv: aktiv ? '1' : '0' }) });
              if (!res.ok || res.redirected) throw Error();
            }
            if (aktiv) fav.add(wert); else fav.delete(wert);
          }
        } catch {
          byId('favoriten-hinweis').textContent = 'Speichern fehlgeschlagen. Bitte Anmeldung prüfen.';
          return;
        } finally { button.disabled = false; }
        try { if (!server) localStorage.setItem(name, JSON.stringify([...fav])); }
        catch { byId('favoriten-hinweis').textContent = 'Favoriten nur auf dieser Seite verfügbar.'; }
        markieren();
        filtern();
      };
      markieren();
      card.append(button);
    }
    function aufbereiten() {
      cards = [...document.querySelectorAll('#katalog .appkarte')];
      for (const card of cards) {
        card.querySelectorAll('a[target]').forEach(vorschau);
        merkknopf(card);
      }
      filtern();
    }
    const ansicht = 'classroom-katalog:' + form.dataset.korb;
    function merken() {
      try { sessionStorage.setItem(ansicht, JSON.stringify({ filter: filter.value, kompakt: byId('katalog').classList.contains('kompakt') })); }
      catch { /* Die aktuelle Auswahl bleibt benutzbar. */ }
    }
    filter.onchange = () => { filtern(); merken(); };
    byId('kompakt').onclick = event => {
      const aktiv = byId('katalog').classList.toggle('kompakt');
      event.target.setAttribute('aria-pressed', aktiv);
      merken();
    };
    document.addEventListener('katalog:reset', () => { filter.value = ''; filtern(); merken(); });
    document.addEventListener('katalog:neu', event => {
      try {
        daten = JSON.parse(event.detail || '{}');
        zuletzt = new Set(daten.zuletzt);
      } catch { /* Bisherige Angaben behalten. */ }
      aufbereiten();
    });
    try {
      const alt = JSON.parse(sessionStorage.getItem(ansicht) || '{}');
      if (alt.filter) filter.value = alt.filter;
      if (alt.kompakt) byId('kompakt').click();
    } catch { /* Standardansicht verwenden. */ }
    aufbereiten();
  }

  function matrixPoll(script) {
    const body = byId('matrix-body'), stand = byId('matrix-stand');
    const filter = byId('matrix-filter'), sort = byId('matrix-sort');
    let rows = [...body.querySelectorAll('tr[data-status]')];
    function anzeigen() {
      if (!rows.length) { byId('keine').hidden = true; return; }
      const liste = [...rows];
      if (sort.value === 'name') liste.sort((a,b) => a.cells[0].textContent.localeCompare(b.cells[0].textContent, 'de'));
      else if (sort.value) liste.sort((a,b) => (a.dataset.fertig - b.dataset.fertig) * (sort.value === 'auf' ? 1 : -1));
      for (const row of liste) row.hidden = !!filter.value && row.dataset.status !== filter.value;
      byId('keine').hidden = liste.some(row => !row.hidden);
      body.replaceChildren(...liste);
    }
    sort.onchange = filter.onchange = anzeigen;
    let laeuft = false, letzterStand = new Date();
    async function aktualisieren() {
      if (laeuft || document.hidden) return;
      laeuft = true;
      try {
        const res = await fetch(script.dataset.url, { cache: 'no-store' });
        if (!res.ok) throw Error();
        const daten = await res.json();
        const fokus = body.contains(document.activeElement) ? document.activeElement : null;
        const offen = [...body.querySelectorAll('details[open]')].map(d => [d.closest('tr').cells[0].textContent, d.closest('td').cellIndex]);
        const neu = document.createElement('tbody');
        neu.innerHTML = daten.leer ? "<tr><td colspan='" + daten.n_spalten + "'>Noch keine Teilnahmen.</td></tr>" :
          daten.zeilen.map(z => `<tr data-status="${z.status}" data-fertig="${z.fertig}">${z.kopf}<td>${z.fertig} / ${daten.n_spalten - 2}</td>${z.zellen_html}</tr>`).join('');
        rows = [...neu.querySelectorAll('tr[data-status]')];
        if (fokus) {
          const name = fokus.closest('tr').cells[0].textContent;
          const index = fokus.closest('td').cellIndex;
          const ziel = rows.find(row => row.cells[0].textContent === name)?.cells[index]?.querySelector('summary');
          if (ziel) requestAnimationFrame(() => ziel.focus({ preventScroll: true }));
        }
        for (const [name, index] of offen) {
          const detail = rows.find(row => row.cells[0].textContent === name)?.cells[index]?.querySelector('details');
          if (detail) detail.open = true;
        }
        if (!rows.length) body.replaceChildren(...neu.rows);
        anzeigen();
        byId('zahlen').innerHTML = daten.zahlen;
        byId('fehler-ranking').innerHTML = daten.ranking_html ?
          '<h2>Häufige Fehler in den letzten Runden</h2><ul>' + daten.ranking_html + '</ul>' : '';
        letzterStand = new Date(daten.ts * 1000);
        stand.textContent = 'Aktualisiert um ' + letzterStand.toLocaleTimeString('de-DE');
      } catch {
        stand.textContent = 'Keine Verbindung · letzter Stand ' + letzterStand.toLocaleTimeString('de-DE');
      } finally { laeuft = false; }
    }
    document.addEventListener('visibilitychange', aktualisieren);
    setInterval(aktualisieren, 10000);
  }
})();
