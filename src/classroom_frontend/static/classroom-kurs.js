(() => {
  'use strict';
  const kurs = document.querySelector('.kurs');
  if (!kurs) return;
  const find = selector => kurs.querySelector(selector);
  const all = selector => [...kurs.querySelectorAll(selector)];
  const form = find('form');
  const wahl = form.elements.lerngruppe;
  const tabs = find('.kurs-tabs');
  const banner = find('.kurs-banner');
  const kapitel = all('.kurs-kapitel');
  const wechsel = find('#kurs-wahl select');
  const wahlTitel = find('#kurs-wahl h3').textContent;
  const suche = find('[type=search]');
  const stufe = find('#kurs-filter select');
  const felder = find('#kurs-felder');
  const start = find('#kurs-vorbereiten');
  const boxes = all('[name=pos]');
  const plan = kurs.closest('.plan');
  const key = 'kurs:' + plan.dataset.owner + ':' + plan.dataset.ansicht + ':' + form.elements.fassung.value;
  const entwürfe = new Map();
  let gruppe = wahl?.value || '';
  let planen = false;
  let index = 0;
  let titelGeändert = false;
  let offenerModus = form.elements.modus?.value;
  const name = box => box.nextElementSibling.firstChild.textContent;
  const kapitelVon = box => box.closest('.kurs-kapitel');

  function filtern() {
    const q = planen ? suche.value.trim().toLocaleLowerCase('de') : '';
    const niveau = planen ? stufe.value : '';
    kapitel.forEach((abschnitt, i) => {
      const passt = abschnitt.dataset.titel.toLocaleLowerCase('de').includes(q);
      let sichtbar = false;
      let anzahl = 0;
      const weitere = abschnitt.querySelector('.kurs-inhalte');
      for (const zeile of abschnitt.querySelectorAll('li')) {
        const box = zeile.querySelector('input');
        zeile.hidden = (!passt && !zeile.textContent.toLocaleLowerCase('de').includes(q)) ||
          Boolean(niveau && box?.dataset.stufe !== niveau);
        if (box && !planen && ++anzahl > 4) zeile.hidden = true;
        sichtbar ||= !zeile.hidden;
      }
      if (weitere) {
        weitere.hidden = !weitere.querySelector('li:not([hidden])');
        weitere.open = planen && !weitere.hidden;
      }
      if (i === index) find('#kurs-mehr').hidden = planen || anzahl <= 4;
      abschnitt.hidden = (!q && i !== index) || !sichtbar;
    });
    find('#kurs-kein-treffer').hidden = kapitel.some(k => !k.hidden);
  }

  function anzeigen(n, modus) {
    index = n;
    planen = modus;
    wechsel.value = String(n);
    suche.value = stufe.value = '';
    kurs.classList.toggle('planung', planen);
    find('#kurs-bilanz').hidden = planen;
    find('#kurs-navigation').hidden = !planen;
    find('#kurs-filter').hidden = !planen;
    find('#kurs-wahl h3').textContent = planen ? 'Kapitel' : wahlTitel;
    banner.hidden = planen;
    banner.querySelector('small').textContent = 'Kapitel ' + (index + 1) + ' von ' + kapitel.length;
    banner.querySelector('h2').textContent = kapitel[n].dataset.titel;
    for (const button of tabs.children) button.setAttribute('aria-pressed', String(Boolean(+button.dataset.plan) === planen));
    for (const button of all('[data-kapitel]')) button.setAttribute('aria-pressed', String(+button.dataset.kapitel === n));
    filtern();
    try { sessionStorage.setItem(key + ':' + gruppe, String(n)); } catch {}
  }

  function bilanz() {
    for (const link of all('[data-lernstand]')) link.hidden = link.dataset.lernstand !== gruppe;
    const zeilen = all('#kurs-bilanz article');
    for (const row of zeilen) row.hidden = row.dataset.gruppe !== gruppe;
    const neu = zeilen.find(row => !row.hidden);
    const karte = find('#kurs-zuletzt');
    find('#kurs-leer').hidden = Boolean(neu);
    karte.hidden = !neu;
    if (!neu) return;
    const {gesamt, fertig, aktiv} = neu.dataset;
    karte.querySelector('h3').textContent = neu.querySelector('a').textContent;
    karte.querySelector('a').href = neu.querySelector('a[href$="#auswertung"]').href;
    karte.querySelector('strong').textContent = +gesamt ? Math.round(100 * fertig / gesamt) + ' % abgeschlossen' : 'Noch keine Teilnahmen';
    const punkte = karte.querySelector('.kurs-punkte');
    punkte.replaceChildren();
    // Ein Feld je Person bei üblichen Klassengrößen, keine personenbezogene Reihenfolge.
    if (+gesamt <= 60) {
      for (let i = 0; i < gesamt; i++) {
        const punkt = document.createElement('span');
        punkt.className = i < fertig ? 'fertig' : i < +fertig + +aktiv ? 'aktiv' : 'offen';
        punkte.append(punkt);
      }
    }
    const liste = karte.querySelector('dl');
    liste.replaceChildren();
    for (const [label, wert] of [['Abgeschlossen', fertig], ['In Arbeit', aktiv], ['Nicht begonnen', gesamt - fertig - aktiv]]) {
      const dt = document.createElement('dt');
      const dd = document.createElement('dd');
      dt.textContent = label;
      dd.textContent = wert;
      liste.append(dt, dd);
    }
  }

  function korb() {
    if (!felder) return;
    const auswahl = [...new Map(boxes.filter(b => b.checked).map(b => [b.value, b])).values()];
    const liste = find('#kurs-korb ol');
    liste.replaceChildren();
    for (const box of auswahl) {
      const zeile = document.createElement('li');
      const entfernen = document.createElement('button');
      entfernen.type = 'button';
      entfernen.textContent = '×';
      entfernen.setAttribute('aria-label', name(box) + ' entfernen');
      entfernen.onclick = () => {
        box.checked = false;
        box.dispatchEvent(new Event('input', {bubbles:true}));
      };
      zeile.append(name(box), entfernen);
      liste.append(zeile);
    }
    const n = auswahl.length;
    const zeiten = auswahl.map(b => +b.dataset.dauer);
    const sek = zeiten.reduce((a, b) => a + b, 0);
    const dauer = sek < 60 ? sek + ' s' : Math.round(sek / 60) + ' min';
    find('#kurs-zahl').textContent = n;
    find('#kurs-summe').textContent = n + (n === 1 ? ' Übung' : ' Übungen') +
      (n && zeiten.every(Boolean) ? ' · ca. ' + dauer + ' je Runde' : '');
    if (!titelGeändert) form.elements.titel.value = (auswahl.length ? kapitelVon(auswahl[0]) : kapitel[index])
      .dataset.titel.slice(0, form.elements.titel.maxLength);
    find('#kurs-empfang').textContent = gruppe
      ? 'Für ' + wahl.selectedOptions[0].textContent + ' · Persönlicher Code erforderlich'
      : 'Ohne feste Lerngruppe';
    start.disabled = !n;
    if (!n) felder.hidden = true;
    find('#kurs-sprung').hidden = !n;
    start.hidden = !felder.hidden;
    // Gemeinsame Begrenzung und Titelvalidierung der Unterrichtsplanung aktualisieren.
    form.dispatchEvent(new Event('input'));
  }

  function wechseln() {
    if (felder) {
      const {titel, tage} = form.elements;
      entwürfe.set(gruppe, {werte: new Set(boxes.filter(b => b.checked).map(b => b.value)),
        titel:titel.value, titelGeändert, tage:tage.value});
    }
    gruppe = wahl?.value || '';
    if (felder) {
      const entwurf = entwürfe.get(gruppe);
      for (const box of boxes) box.checked = entwurf?.werte.has(box.value) || false;
      titelGeändert = entwurf?.titelGeändert || false;
      form.elements.titel.value = entwurf?.titel || '';
      form.elements.tage.value = entwurf?.tage || form.elements.tage.defaultValue;
      form.elements.modus.value = gruppe ? 'code' : offenerModus;
      felder.hidden = true;
    }
    initialisieren();
  }

  function initialisieren() {
    for (const link of all('.begleiten')) {
      const url = new URL(link.href);
      if (gruppe) url.searchParams.set('lerngruppe', gruppe);
      else url.searchParams.delete('lerngruppe');
      link.href = url.href;
    }
    let n = 0;
    try { n = Number(sessionStorage.getItem(key + ':' + gruppe)); } catch {}
    anzeigen(kapitel[n] ? n : 0, planen);
    bilanz();
    korb();
  }

  function springen() {
    const i = kapitel.findIndex(k => [...k.querySelectorAll('[data-anker]')].some(row => row.dataset.anker === location.hash.slice(1)));
    if (i >= 0) anzeigen(i, true);
  }
  window.addEventListener('hashchange', springen, true);
  wahl?.addEventListener('change', wechseln);
  for (const button of all('[data-plan]')) button.onclick = () => anzeigen(index, Boolean(+button.dataset.plan));
  for (const button of all('[data-kapitel]')) button.onclick = () => anzeigen(+button.dataset.kapitel, true);
  wechsel.onchange = () => anzeigen(+wechsel.value, planen);
  suche.oninput = stufe.onchange = filtern;
  suche.onkeydown = e => { if (e.key === 'Enter') e.preventDefault(); };
  if (felder) {
    felder.hidden = true;
    form.elements.modus.addEventListener('change', () => { offenerModus = form.elements.modus.value; });
    form.elements.titel.addEventListener('input', () => { titelGeändert = true; });
    find('#kurs-sprung').onclick = () => find('#kurs-korb').scrollIntoView({block:'start'});
    start.onclick = () => {
      start.hidden = true;
      felder.hidden = false;
      form.elements.titel.focus();
    };
    find('#kurs-zurueck').onclick = () => {
      felder.hidden = true;
      start.hidden = false;
      start.focus();
    };
    for (const box of boxes) box.oninput = () => {
      for (const other of boxes) if (other.value === box.value) other.checked = box.checked;
      korb();
    };
  }
  tabs.hidden = find('#kurs-wahl').hidden = false;
  initialisieren();
  springen();
})();
