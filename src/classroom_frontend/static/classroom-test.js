/* classroom-test.js — Oberfläche für Kompetenztests (`classroom.test/1`).
   Zeigt Aufgaben, sammelt Antworten und stellt die Auswertung des Servers dar. Lösungen kommen erst mit
   der Auswertung. Alle Texte werden als DOM-Knoten gesetzt, nie als HTML.

   Einbinden: ClassroomTest.starte({ziel, senden, kompetenzen?, extra?, gewertet?, fertig?, fehlertext?})
   - senden(body) liefert das JSON zu {kompetenzen} (neue Fassung) bzw. {kompetenzen, attempt, antworten} (Wertung)
   - gewertet(ergebnis) nach jeder Kompetenz, fertig(summe) am Ende
   Auf der Seite /classroom/test/… startet der Test selbst und meldet das Ergebnis wie eine Lernapp. */
(function (g) {
  'use strict';

  /* Auszeichnung: ^{hoch} _{tief} frac{a}{b} **fett** `code`, Zeilenumbruch. */
  const TOKEN = /\^\{([^{}]*)\}|_\{([^{}]*)\}|frac\{([^{}]*)\}\{([^{}]*)\}|\*\*(.+?)\*\*|`([^`]+)`|(\n)/g;
  function zerlegen(text) {
    const out = [];
    let ende = 0;
    for (const m of String(text).matchAll(TOKEN)) {
      if (m.index > ende) out.push(['text', text.slice(ende, m.index)]);
      if (m[1] !== undefined) out.push(['sup', m[1]]);
      else if (m[2] !== undefined) out.push(['sub', m[2]]);
      else if (m[3] !== undefined) out.push(['bruch', m[3], m[4]]);
      else if (m[5] !== undefined) out.push(['b', m[5]]);
      else if (m[6] !== undefined) out.push(['code', m[6]]);
      else out.push(['br']);
      ende = m.index + m[0].length;
    }
    if (ende < text.length) out.push(['text', text.slice(ende)]);
    return out;
  }

  /** Abschnitte eines Graphen y = a(x−h)^n + k; an der Polstelle getrennt. */
  function kurve(graph, x, y, schritte = 240) {
    const {a, n, h, k} = graph, teile = [[]], hoehe = y[1] - y[0];
    for (let i = 0; i <= schritte; i++) {
      const px = x[0] + (x[1] - x[0]) * i / schritte, basis = px - h;
      if (n < 0 && teile.at(-1).length && (teile.at(-1).at(-1)[0] - h) * basis <= 0) teile.push([]);
      if (n < 0 && Math.abs(basis) < 1e-9) continue;
      const py = a * basis ** n + k;
      // Weit außerhalb abschneiden; die Form am Rand bleibt durch den Clip-Pfad erhalten.
      teile.at(-1).push([px, Math.max(y[0] - 9 * hoehe, Math.min(y[1] + 9 * hoehe, py))]);
    }
    return teile.filter(teil => teil.length > 1);
  }

  function leereFelder(antworten) {
    return Object.values(antworten).reduce((summe, werte) => summe + (werte.length
      ? werte.filter(wert => wert === null || wert === '').length : 1), 0);
  }

  function gesamt(ergebnisse) {
    const liste = Object.values(ergebnisse);
    return {richtig: liste.reduce((s, k) => s + k.richtig, 0), gesamt: liste.reduce((s, k) => s + k.gesamt, 0),
      bestanden: liste.filter(k => k.bestanden).length, kompetenzen: liste.length};
  }

  /** Tasten des Zahlenblocks je Feldart, vier je Zeile. */
  function tasten(art) {
    const reihen = [['7', '8', '9', '⌫'], ['4', '5', '6', '−'], ['1', '2', '3', '/'], ['0', ',', '◀', '▶']];
    if (art === 'term') reihen.push(['x', '^', '+', '·'], ['(', ')']);
    if (art === 'menge') reihen.push([';']);
    return reihen;
  }

  /** Taste auf Text mit Auswahl anwenden: [Text, Cursorposition]. */
  function tippen(text, von, bis, taste) {
    if (taste === '◀') return [text, Math.max(0, von - 1)];
    if (taste === '▶') return [text, Math.min(text.length, bis + 1)];
    if (taste === '⌫') {
      const ab = von === bis ? Math.max(0, von - 1) : von;
      return [text.slice(0, ab) + text.slice(bis), ab];
    }
    return [text.slice(0, von) + taste + text.slice(bis), von + taste.length];
  }

  /** Höchstens zwei verschiedene Übungslinks zu nicht bestandenen Kompetenzen, in der Reihenfolge des Tests. */
  function uebungslinks(ergebnisse) {
    const links = new Map();
    for (const k of ergebnisse) if (!k.bestanden && k.ueben?.href && !links.has(k.ueben.href)) links.set(k.ueben.href, k.ueben.titel);
    return [...links].slice(0, 2);
  }

  if (typeof module !== 'undefined' && module.exports) module.exports = {zerlegen, kurve, leereFelder, gesamt, tasten, tippen, uebungslinks};
  if (typeof document === 'undefined') return;

  function el(name, attrs = {}, ...kinder) {
    const node = document.createElement(name);
    for (const [key, value] of Object.entries(attrs)) {
      if (key.startsWith('on')) node[key] = value;
      else if (value !== null && value !== false && value !== undefined) node.setAttribute(key, value === true ? '' : value);
    }
    node.append(...kinder.filter(kind => kind !== null && kind !== undefined));
    return node;
  }

  function markup(text) {
    const out = document.createDocumentFragment();
    for (const [art, inhalt, zweiter] of zerlegen(String(text))) {
      if (art === 'text') out.append(inhalt);
      else if (art === 'br') out.append(el('br'));
      else if (art === 'bruch') out.append(el('span', {class: 'kt-bruch', role: 'img', 'aria-label': inhalt + ' durch ' + zweiter},
        el('span', {}, inhalt), el('span', {}, zweiter)));
      else out.append(el(art, {}, inhalt));
    }
    return out;
  }

  // ---------------------------------------------------------------- Grafiken

  const NS = 'http://www.w3.org/2000/svg';
  let clipNummer = 0;
  function svg(name, attrs = {}, ...kinder) {
    const node = document.createElementNS(NS, name);
    for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, value);
    node.append(...kinder);
    return node;
  }
  function bild(breite, hoehe, beschreibung, ...kinder) {
    return svg('svg', {viewBox: `0 0 ${breite} ${hoehe}`, role: 'img', 'aria-label': beschreibung,
      class: 'kt-bild', width: breite, height: hoehe}, ...kinder);
  }
  const FARBEN = ['#1565c0', '#a43d00', '#2e7d32', '#6a1b9a'];

  const grafiken = {
    punktefeld({zeilen, spalten, teilung}) {
      const r = 14, kinder = [];
      for (let z = 0; z < zeilen; z++) for (let s = 0; s < spalten; s++) {
        kinder.push(svg('circle', {cx: 8 + s * r + (teilung && s >= teilung ? 8 : 0), cy: 8 + z * r, r: 4.6,
          fill: teilung && s >= teilung ? FARBEN[1] : FARBEN[0]}));
      }
      return bild(spalten * r + (teilung ? 10 : 2), zeilen * r + 2,
        `Punktefeld mit ${zeilen} Reihen und ${spalten} Spalten` + (teilung ? `, geteilt nach ${teilung} Spalten` : ''), ...kinder);
    },
    flaeche({oben, links, felder}) {
      const breite = 280, hoehe = 170, x0 = 40, y0 = 28, kinder = [];
      // Kurze Seiten bleiben lesbar: nur annähernd maßstäblich.
      const teile = (werte, laenge) => {
        const gewichte = werte.map(w => Math.sqrt(Math.abs(w)) + 1.5), summe = gewichte.reduce((a, b) => a + b, 0);
        return gewichte.map(w => w / summe * laenge);
      };
      const bs = teile(oben, breite), hs = teile(links, hoehe);
      let y = y0;
      hs.forEach((h, i) => {
        let x = x0;
        kinder.push(svg('text', {x: x0 - 8, y: y + h / 2 + 5, 'text-anchor': 'end'}, String(links[i])));
        bs.forEach((b, j) => {
          if (!i) kinder.push(svg('text', {x: x + b / 2, y: y0 - 9, 'text-anchor': 'middle'}, String(oben[j])));
          kinder.push(svg('rect', {x, y, width: b, height: h, fill: (i + j) % 2 ? '#fff4e5' : '#eaf2fb', stroke: '#17191d'}));
          const wert = felder[i * oben.length + j];
          if (wert) kinder.push(svg('text', {x: x + b / 2, y: y + h / 2 + 5, 'text-anchor': 'middle'}, wert));
          x += b;
        });
        y += h;
      });
      return bild(breite + 46, hoehe + 34, `Rechteck, oben ${oben.join(' und ')}, links ${links.join(' und ')}` +
        (felder.length ? `, Felder ${felder.map(f => f || 'leer').join(', ')}` : ''), ...kinder);
    },
    rechenstrich({knoten, spruenge}) {
      // Maßstäblich, aber mit Platz für jede Zahl und jeden Sprung.
      const breite = 420, platz = breite - 52, luecken = knoten.slice(1).map((wert, i) => Math.abs(wert - knoten[i]));
      const summe = luecken.reduce((a, b) => a + b, 0) || 1, mindest = Math.min(46, platz / luecken.length);
      const rest = platz - mindest * luecken.length, orte = [26];
      for (const luecke of luecken) orte.push(orte.at(-1) + mindest + rest * luecke / summe);
      const kinder = [
        svg('line', {x1: 10, y1: 62, x2: breite - 10, y2: 62, stroke: '#17191d', 'stroke-width': 2})];
      knoten.forEach((wert, i) => {
        kinder.push(svg('line', {x1: orte[i], y1: 56, x2: orte[i], y2: 68, stroke: '#17191d', 'stroke-width': 2}),
          svg('text', {x: orte[i], y: 86, 'text-anchor': 'middle'}, String(wert)));
        if (i && spruenge[i - 1] !== undefined) {
          const a = orte[i - 1], b = orte[i];
          kinder.push(svg('path', {d: `M${a} 55 Q${(a + b) / 2} 10 ${b} 55`, fill: 'none', stroke: FARBEN[0], 'stroke-width': 2}),
            svg('text', {x: (a + b) / 2, y: 24, 'text-anchor': 'middle', fill: FARBEN[0]}, spruenge[i - 1]));
        }
      });
      return bild(breite, 94, `Rechenstrich mit ${knoten.join(', ')}` +
        (spruenge.length ? ` und den Sprüngen ${spruenge.join(', ')}` : ''), ...kinder);
    },
    koordinaten({x, y, graphen}) {
      const e = Math.min(38, 300 / Math.max(x[1] - x[0], y[1] - y[0])), rand = 14;
      const px = v => rand + (v - x[0]) * e, py = v => rand + (y[1] - v) * e;
      const breite = (x[1] - x[0]) * e + 2 * rand, hoehe = (y[1] - y[0]) * e + 2 * rand;
      const id = 'kt-clip-' + (++clipNummer), kinder = [svg('clipPath', {id},
        svg('rect', {x: rand, y: rand, width: breite - 2 * rand, height: hoehe - 2 * rand}))];
      const nullX = Math.max(x[0], Math.min(x[1], 0)), nullY = Math.max(y[0], Math.min(y[1], 0));
      for (let i = x[0]; i <= x[1]; i++) kinder.push(svg('line', {x1: px(i), x2: px(i), y1: py(y[0]), y2: py(y[1]),
        stroke: i === 0 ? '#17191d' : '#d5d8dd', 'stroke-width': i === 0 ? 1.8 : 1}));
      for (let i = y[0]; i <= y[1]; i++) kinder.push(svg('line', {x1: px(x[0]), x2: px(x[1]), y1: py(i), y2: py(i),
        stroke: i === 0 ? '#17191d' : '#d5d8dd', 'stroke-width': i === 0 ? 1.8 : 1}));
      for (let i = x[0]; i <= x[1]; i++) if (i) kinder.push(svg('text', {x: px(i), y: py(nullY) + 13, 'text-anchor': 'middle', 'font-size': 11}, String(i).replace('-', '−')));
      for (let i = y[0]; i <= y[1]; i++) if (i) kinder.push(svg('text', {x: px(nullX) - 4, y: py(i) + 4, 'text-anchor': 'end', 'font-size': 11}, String(i).replace('-', '−')));
      const namen = [];
      graphen.forEach((graph, i) => {
        const teile = kurve(graph, x, y), farbe = FARBEN[i % FARBEN.length];
        for (const teil of teile) kinder.push(svg('path', {'clip-path': `url(#${id})`, fill: 'none', stroke: farbe, 'stroke-width': 2.6,
          d: 'M' + teil.map(([a, b]) => px(a).toFixed(1) + ' ' + py(b).toFixed(1)).join('L')}));
        if (!graph.name) return;
        // Name an einem gut sichtbaren Punkt, möglichst weit von den bisherigen Namen und den Achsen.
        const punkte = teile.flat().filter(([a, b]) => a > x[0] + .3 && a < x[1] - .3 && b > y[0] + .5 && b < y[1] - .5);
        const abstand = p => Math.min(Math.abs(p[0]) * 1.5, Math.abs(p[1]) * 1.5, ...namen.map(q => Math.hypot(p[0] - q[0], p[1] - q[1])));
        const ort = punkte.sort((p, q) => abstand(q) - abstand(p))[0] || [x[1] - 1, y[1] - 1];
        namen.push(ort);
        kinder.push(svg('text', {x: px(ort[0]) + 7, y: py(ort[1]) + 4, fill: farbe, 'font-weight': 700, 'font-size': 16,
          stroke: '#fff', 'stroke-width': 4, 'paint-order': 'stroke'}, graph.name));
      });
      return bild(breite, hoehe, `Koordinatensystem, x von ${x[0]} bis ${x[1]}, y von ${y[0]} bis ${y[1]}, ` +
        (graphen.length === 1 ? 'ein Graph' : `Graphen ${graphen.map(f => f.name).join(', ')}`), ...kinder);
    },
    tabelle({kopf, zeilen}) {
      return el('div', {class: 'kt-tabelle'}, el('table', {},
        el('thead', {}, el('tr', {}, ...kopf.map(text => el('th', {scope: 'col'}, markup(text))))),
        el('tbody', {}, ...zeilen.map(zeile => el('tr', {}, ...zeile.map(text => el('td', {}, markup(text))))))));
    },
    klasse({name, attribute, methoden}) {
      const teil = werte => el('ul', {}, ...werte.map(wert => el('li', {}, wert)));
      return el('div', {class: 'kt-klasse', role: 'group', 'aria-label': 'Klassendiagramm ' + name}, el('b', {}, name), teil(attribute), teil(methoden));
    }
  };

  // ---------------------------------------------------------------- Aufgaben: {node, antwort(), werten(ergebnis)}

  const BESCHRIFTUNG = {'⌫': 'Löschen', '−': 'Minus', '/': 'Bruchstrich', ',': 'Komma', '^': 'Hochzahl', '·': 'Mal', '+': 'Plus',
    ';': 'Semikolon', '◀': 'Cursor nach links', '▶': 'Cursor nach rechts', '(': 'Klammer auf', ')': 'Klammer zu'};

  /** Auf Touchgeräten ersetzt ein Zahlenblock die Bildschirmtastatur: Ihr fehlen oft Minus, Bruchstrich und ^. */
  function zahlenblock(input, art) {
    if (!['zahl', 'menge', 'term'].includes(art) || !g.matchMedia?.('(pointer: coarse)').matches) return;
    input.inputMode = 'none';
    input.addEventListener('focus', () => {
      const form = input.form;
      if (!form || input.readOnly || input.inputMode !== 'none') return;
      form.querySelector('.kt-block')?.remove();
      const druck = taste => {
        const [text, ort] = tippen(input.value, input.selectionStart, input.selectionEnd, taste);
        if (text.length <= input.maxLength) input.value = text;
        input.setSelectionRange(ort, ort);
        input.dispatchEvent(new Event('input', {bubbles: true}));
      };
      const knopf = (text, attrs) => el('button', {type: 'button', ...attrs}, text);
      const block = el('div', {class: 'kt-block', role: 'group', 'aria-label': 'Zahlenblock'},
        ...tasten(art).flat().map(taste => knopf(taste, {'aria-label': BESCHRIFTUNG[taste], onclick: () => druck(taste)})),
        knopf('ABC', {'aria-label': 'Normale Tastatur', onclick: () => {
          block.remove();
          for (const feld of form.querySelectorAll('.kt-feld')) feld.inputMode = '';
          input.blur();
          input.focus();
        }}));
      block.onpointerdown = event => event.preventDefault();   // Fokus und Cursor bleiben im Feld
      form.append(block);
      input.scrollIntoView({block: 'center'});
    });
  }

  function ueben(ergebnisse) {
    const links = uebungslinks(ergebnisse);
    return links.length ? el('div', {class: 'kt-ueben'}, el('b', {}, 'Das übst du hier:'),
      el('ul', {}, ...links.map(([href, titel]) => el('li', {}, el('a', {href, target: '_blank', rel: 'noopener'}, titel + ' ↗'))))) : null;
  }

  const marke = richtig => el('span', {class: 'kt-marke ' + (richtig ? 'richtig' : 'falsch')}, richtig ? '✓ richtig' : '✗ noch nicht');

  const typen = {
    eingabe(aufgabe) {
      const felder = aufgabe.felder.map((feld, i) => {
        const input = el('input', {type: 'text', autocomplete: 'off', autocapitalize: 'off', spellcheck: 'false', maxlength: 200,
          class: 'kt-feld ' + feld.art, 'aria-label': feld.vor || feld.nach ? null : 'Antwort ' + (i + 1)});
        return {input, zeile: el('label', {class: 'kt-eingabe'}, el('span', {}, markup(feld.vor)), input, feld.nach ? el('span', {}, markup(feld.nach)) : null)};
      });
      const arten = new Set(aufgabe.felder.map(feld => feld.bruch ? 'bruch' : feld.art));
      felder.forEach((feld, i) => zahlenblock(feld.input, aufgabe.felder[i].art));
      const hilfe = [arten.has('bruch') ? 'Brüche schreibst du mit Schrägstrich, zum Beispiel 3/7.' : '',
        arten.has('term') ? 'Hochzahlen schreibst du mit ^, zum Beispiel 3^6.' : '',
        arten.has('menge') ? 'Mehrere Zahlen trennst du mit einem Semikolon. Gibt es nur eine, schreib nur diese.' : ''].filter(Boolean).join(' ');
      return {
        node: el('div', {}, el('div', {class: 'kt-felder'}, ...felder.map(feld => feld.zeile)), hilfe ? el('p', {class: 'kt-hilfe'}, hilfe) : null),
        antwort: () => felder.map(feld => feld.input.value.trim()),
        werten(ergebnis) {
          felder.forEach((feld, i) => {
            feld.input.readOnly = true;
            feld.input.setAttribute('aria-invalid', String(!ergebnis.felder[i]));
            feld.zeile.append(marke(ergebnis.felder[i]));
          });
        }
      };
    },
    auswahl(aufgabe, name) {
      const boxen = aufgabe.optionen.map(text => {
        const input = el('input', {type: aufgabe.mehrere ? 'checkbox' : 'radio', name});
        return {input, zeile: el('label', {class: 'kt-option'}, input, el('span', {}, markup(text)))};
      });
      return {
        node: el('div', {role: 'group'}, aufgabe.mehrere ? el('p', {class: 'kt-hilfe'}, 'Mehrere Antworten können stimmen.') : null, ...boxen.map(box => box.zeile)),
        antwort: () => boxen.flatMap((box, i) => box.input.checked ? [i] : []),
        werten(ergebnis) {
          for (const box of boxen) box.input.disabled = true;
          this.node.append(marke(ergebnis.richtig));
        }
      };
    },
    zuordnung(aufgabe, name) {
      const liste = aufgabe.kategorien.length > 4 || aufgabe.kategorien.some(text => text.length > 26);
      const zeilen = aufgabe.zeilen.map((text, i) => {
        if (liste) {
          const select = el('select', {'aria-label': text}, el('option', {value: ''}, 'Auswählen …'),
            ...aufgabe.kategorien.map((kategorie, k) => el('option', {value: k}, kategorie)));
          return {node: el('div', {class: 'kt-zuordnung'}, el('span', {}, markup(text)), select),
            wert: () => select.value === '' ? null : Number(select.value), sperren: () => { select.disabled = true; }};
        }
        const radios = aufgabe.kategorien.map(() => el('input', {type: 'radio', name: name + '-' + i}));
        return {node: el('fieldset', {class: 'kt-zuordnung'}, el('legend', {}, markup(text)), el('div', {class: 'kt-pillen'},
          ...radios.map((radio, k) => el('label', {}, radio, el('span', {}, markup(aufgabe.kategorien[k])))))),
        wert: () => { const k = radios.findIndex(radio => radio.checked); return k < 0 ? null : k; },
        sperren: () => radios.forEach(radio => { radio.disabled = true; })};
      });
      return {
        node: el('div', {}, ...zeilen.map(zeile => zeile.node)),
        antwort: () => zeilen.map(zeile => zeile.wert()),
        werten(ergebnis) { zeilen.forEach((zeile, i) => { zeile.sperren(); zeile.node.append(marke(ergebnis.felder[i])); }); }
      };
    },
    reihenfolge(aufgabe) {
      let gelegt = [], gesperrt = false;
      const ziel = el('ol', {class: 'kt-gelegt' + (aufgabe.als_code ? ' code' : '')});
      const vorrat = el('div', {class: 'kt-vorrat' + (aufgabe.als_code ? ' code' : '')});
      const zeichnen = fokus => {
        ziel.replaceChildren(...gelegt.map(i => el('li', {}, el('button', {type: 'button', disabled: gesperrt, 'data-i': i,
          'aria-label': aufgabe.zeilen[i] + ' entfernen', onclick: () => { gelegt = gelegt.filter(x => x !== i); zeichnen(i); }}, markup(aufgabe.zeilen[i])))));
        vorrat.replaceChildren(...aufgabe.zeilen.map((text, i) => gelegt.includes(i) ? null : el('button', {type: 'button', disabled: gesperrt, 'data-i': i,
          onclick: () => { gelegt.push(i); zeichnen(); }}, markup(text))).filter(Boolean));
        if (fokus !== undefined) vorrat.querySelector(`[data-i="${fokus}"]`)?.focus();
        else if (gelegt.length) (vorrat.querySelector('button') || ziel.querySelector('li:last-child button'))?.focus();
      };
      zeichnen();
      return {
        node: el('div', {}, el('p', {class: 'kt-hilfe'}, 'Tippe die Zeilen in der richtigen Reihenfolge an. Zum Entfernen tippst du noch einmal darauf.' +
          (aufgabe.stoerer ? ' Nicht alle Zeilen gehören dazu.' : '')), ziel, vorrat),
        antwort: () => gelegt,
        werten(ergebnis) { gesperrt = true; zeichnen(); this.node.append(marke(ergebnis.richtig)); }
      };
    }
  };

  function rueckmeldung(ergebnis) {
    const node = el('div', {class: 'kt-rueckmeldung'});
    for (const hinweis of ergebnis.hinweise || []) node.append(el('p', {}, markup(hinweis)));
    if (!ergebnis.richtig && ergebnis.loesung.length) {   // Diagnosen nennen keine Lösungen
      node.append(el('p', {}, el('b', {}, 'Lösung:')), ergebnis.als_code
        ? el('pre', {}, ergebnis.loesung.join('\n'))
        : el('ul', {}, ...ergebnis.loesung.map(text => el('li', {}, markup(text)))));
    }
    if (ergebnis.erklaerung) node.append(el('p', {}, markup(ergebnis.erklaerung)));
    return node.childNodes.length ? node : null;
  }

  // ---------------------------------------------------------------- Ablauf

  let laufNummer = 0;

  async function starte({ziel, senden, kompetenzen = null, extra = {}, gewertet, fertig, fehlertext}) {
    const lauf = ++laufNummer, ergebnisse = {};
    const aktiv = () => lauf === laufNummer && ziel.isConnected;
    const fehler = error => fehlertext ? fehlertext(error) : 'Keine Verbindung. Versuche es erneut.';
    let liste;

    async function fassung(kennungen) {
      return senden({kompetenzen: kennungen});
    }

    function meldeFehler(error, erneut) {
      if (!aktiv()) return;
      ziel.replaceChildren(el('p', {role: 'alert'}, fehler(error)), el('button', {type: 'button', class: 'kt-knopf', onclick: erneut}, 'Erneut versuchen'));
    }

    async function neu(index) {
      ziel.replaceChildren(el('p', {role: 'status'}, 'Aufgaben werden geladen …'));
      try {
        const daten = await fassung([liste[index].id]);
        if (aktiv()) zeige(index, daten.kompetenzen[0], daten.attempt);
      } catch (error) { meldeFehler(error, () => neu(index)); }
    }

    function zeige(index, kompetenz, attempt) {
      const start = Date.now(), form = el('form', {class: 'kt'});
      const kopf = el('h2', {tabindex: '-1'}, /^\d+$/.test(kompetenz.id) ? `Nr. ${kompetenz.id} ` : '', markup(kompetenz.titel));
      if (liste.length > 1) form.append(el('p', {class: 'kt-stand'}, `${index + 1} von ${liste.length}`));
      form.append(kopf);
      let satz;
      const teile = kompetenz.aufgaben.map((aufgabe, i) => {
        const teil = typen[aufgabe.typ](aufgabe, `kt-${lauf}-${index}-${i}`);
        const node = el('section', {class: 'kt-aufgabe'});
        if (aufgabe.kompetenz && aufgabe.kompetenz !== satz) node.append(el('p', {class: 'kt-kompetenz'}, markup(aufgabe.kompetenz)));
        satz = aufgabe.kompetenz;
        node.append(el('p', {class: 'kt-text'}, kompetenz.aufgaben.length > 1 ? el('b', {}, String.fromCharCode(97 + i) + ') ') : null, markup(aufgabe.text)));
        if (aufgabe.code) node.append(el('pre', {}, aufgabe.code));
        if (aufgabe.grafik) node.append(grafiken[aufgabe.grafik.art](aufgabe.grafik));
        node.append(teil.node);
        form.append(node);
        return {id: aufgabe.id, node, teil};
      });
      const hinweis = el('p', {class: 'kt-hinweis', role: 'status'});
      const knopf = el('button', {class: 'kt-knopf haupt'}, 'Auswerten');
      let gewarnt = false;
      form.append(hinweis, el('div', {class: 'kt-knoepfe'}, knopf));
      form.oninput = () => { gewarnt = false; };
      form.onsubmit = async event => {
        event.preventDefault();
        const antworten = Object.fromEntries(teile.map(({id, teil}) => [id, teil.antwort()]));
        const leer = leereFelder(antworten);
        if (leer && !gewarnt) {
          gewarnt = true;
          hinweis.textContent = (leer === 1 ? 'Eine Antwort fehlt' : leer + ' Antworten fehlen') + ' noch. Ergänze sie oder werte trotzdem aus.';
          knopf.textContent = 'Trotzdem auswerten';
          return;
        }
        knopf.disabled = true;
        hinweis.textContent = 'Wird ausgewertet …';
        try {
          const ergebnis = await senden({kompetenzen: [kompetenz.id], attempt, antworten, ...extra});
          if (!aktiv()) return;
          auswertung(index, ergebnis, form, teile, hinweis, knopf, Date.now() - start);
        } catch (error) {
          if (!aktiv()) return;
          hinweis.textContent = fehler(error);
          knopf.disabled = false;
        }
      };
      ziel.replaceChildren(form);
      kopf.focus({preventScroll: true});
      ziel.scrollIntoView({block: 'start'});
    }

    function auswertung(index, ergebnis, form, teile, hinweis, knopf, ms) {
      const kompetenz = ergebnis.kompetenzen[0];
      ergebnisse[kompetenz.id] = {...kompetenz, ms};
      kompetenz.aufgaben.forEach((wertung, i) => {
        teile[i].teil.werten(wertung);
        const text = rueckmeldung(wertung);
        if (text) teile[i].node.append(text);
      });
      hinweis.remove();
      knopf.parentNode.remove();
      form.querySelector('.kt-block')?.remove();
      const titel = el('h3', {tabindex: '-1'}, `${kompetenz.richtig} von ${kompetenz.gesamt} richtig`);
      const letzte = index === liste.length - 1;
      const weiter = el('button', {type: 'button', class: 'kt-knopf haupt', onclick: () => letzte ? abschluss() : neu(index + 1)},
        letzte ? (liste.length > 1 ? 'Ergebnis ansehen' : 'Fertig') : 'Weiter');
      const nochmal = el('button', {type: 'button', class: 'kt-knopf', onclick: () => neu(index)}, 'Noch einmal testen');
      form.append(el('section', {class: 'kt-ergebnis ' + (kompetenz.bestanden ? 'bestanden' : 'offen')}, titel,
        el('p', {}, kompetenz.bestanden ? 'Das kannst du schon.' : 'Das übst du am besten noch.'),
        !kompetenz.bestanden && kompetenz.tipp ? el('p', {}, el('b', {}, 'Tipp: '), markup(kompetenz.tipp)) : null,
        liste.length === 1 ? ueben([kompetenz]) : null,
        el('div', {class: 'kt-knoepfe'}, weiter, nochmal)));
      titel.focus({preventScroll: true});
      titel.scrollIntoView({block: 'center'});
      gewertet?.(ergebnis);
    }

    function abschluss() {
      const summe = gesamt(ergebnisse);
      if (liste.length === 1) { fertig?.(summe, ergebnisse); return; }
      const titel = el('h2', {tabindex: '-1'}, `${summe.bestanden} von ${summe.kompetenzen} geschafft`);
      ziel.replaceChildren(el('div', {class: 'kt'}, titel, el('ul', {class: 'kt-uebersicht'}, ...liste.map((k, i) => {
        const wert = ergebnisse[k.id];
        return el('li', {}, el('span', {}, /^\d+$/.test(k.id) ? `Nr. ${k.id} ` : '', markup(k.titel)), el('span', {class: wert.bestanden ? 'bestanden' : 'offen'},
          `${wert.richtig} von ${wert.gesamt}`), wert.bestanden ? null : el('button', {type: 'button', class: 'kt-knopf', 'aria-label': 'Noch einmal testen: ' + k.titel,
          onclick: () => neu(i)}, 'Noch einmal'));
      })), ueben(liste.map(k => ergebnisse[k.id])), el('div', {class: 'kt-knoepfe'}, el('button', {type: 'button', class: 'kt-knopf haupt', onclick: () => fertig?.(summe, ergebnisse)}, 'Fertig'))));
      titel.focus({preventScroll: true});
      ziel.scrollIntoView({block: 'start'});
    }

    async function beginnen() {
      ziel.replaceChildren(el('p', {role: 'status'}, 'Test wird geladen …'));
      try {
        const daten = await fassung(kompetenzen);
        if (!aktiv()) return;
        liste = daten.kompetenzen.map(({id, titel}) => ({id, titel}));
        zeige(0, daten.kompetenzen[0], daten.attempt);
      } catch (error) { meldeFehler(error, beginnen); }
    }
    await beginnen();
  }

  // ---------------------------------------------------------------- Eigenständige Seite und Aufträge

  const erweiterungen = [];
  // `darstellung` nutzt auch das Klassenspiel in spiele-fernsteuerung (unveränderte Kopie dieser Datei).
  g.ClassroomTest = {starte, darstellung: {el, markup, grafiken, typen}, ext: {register(erweiterung) { erweiterungen.push(erweiterung); }}};

  /** Ergebnis im Format der Lernapps an den umgebenden Auftrag geben. */
  function melden(summe, ergebnisse) {
    const eintraege = Object.values(ergebnisse).flatMap(k => {
      const felder = k.aufgaben.flatMap(aufgabe => aufgabe.felder);
      return felder.map(ok => ({ok, hint: 0, rep: false, ms: k.ms / felder.length, err: []}));
    });
    const runde = {correct: summe.richtig, total: summe.gesamt, withHelp: 0,
      durationMs: Math.round(eintraege.reduce((s, e) => s + e.ms, 0))};
    for (const erweiterung of erweiterungen) erweiterung.round?.(runde, {round: {entries: eintraege}});
    if (g.parent !== g) {
      g.parent.postMessage({type: 'ggs-lernapp-result', version: 1, app: 'kompetenztest', errors: {}, ...runde}, g.location.origin);
    }
  }

  const seite = document.getElementById('kompetenztest');
  if (seite) {
    let token = '';
    const ticket = /(?:^|[#&])cr=([^&]*)/.exec(g.location.hash || '');
    if (ticket) {
      try { token = decodeURIComponent(ticket[1]); } catch { token = ''; }
      g.history.replaceState(null, '', g.location.pathname + g.location.search);
    }
    const auswahl = new URLSearchParams(g.location.search).get('kompetenzen');
    const start = () => starte({
      ziel: seite, kompetenzen: auswahl ? auswahl.split(',') : null,
      async senden(body) {
        const headers = {'Content-Type': 'application/json'};
        if (token) headers.Authorization = 'Bearer ' + token;
        const antwort = await fetch(g.location.pathname + g.location.search, {method: 'POST', redirect: 'error',
          headers, body: JSON.stringify(body)});
        if (!antwort.ok) throw new Error('HTTP ' + antwort.status);
        return antwort.json();
      },
      fertig(summe, ergebnisse) {
        melden(summe, ergebnisse);
        seite.replaceChildren(el('div', {class: 'kt'}, el('h2', {tabindex: '-1'}, `${summe.richtig} von ${summe.gesamt} richtig`),
          el('div', {class: 'kt-knoepfe'}, el('button', {type: 'button', class: 'kt-knopf', onclick: start}, 'Neuer Versuch'))));
        seite.querySelector('h2').focus();
      }
    });
    start();
  }
})(typeof window !== 'undefined' ? window : globalThis);
