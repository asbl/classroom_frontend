'use strict';
const assert = require('node:assert/strict');
const filter = require('../src/classroom_frontend/static/classroom-filter.js');
const ansichten = require('../src/classroom_frontend/static/classroom-ansichten.js');
const katalog = require('../src/classroom_frontend/static/classroom-katalog.js');
const classroom = require('../src/classroom_frontend/static/classroom.js');
const portal = require('../src/classroom_frontend/static/classroom-portal.js');

let count = 0;
function test(name, run) {
  run();
  count++;
  console.log('ok ' + count + ' - ' + name);
}

test('Filteradresse übernimmt nur ausgefüllte Felder und den Pfad des Formulars', () => {
  const target = filter.filterAdresse('/classroom?alt=1', 'https://example.org/root', [
    ['q', 'Brüche'], ['leer', ' '], ['klasse', 'klasse-05']
  ]);
  const url = new URL(target, 'https://example.org');
  assert.equal(url.pathname, '/classroom');
  assert.equal(url.searchParams.get('q'), 'Brüche');
  assert.equal(url.searchParams.get('klasse'), 'klasse-05');
  assert.equal(url.searchParams.has('leer'), false);
  assert.equal(url.searchParams.has('alt'), false);
});

test('Auswahltext und Titelvalidierung behalten Singular und Längengrenze', () => {
  assert.equal(filter.auswahlText(0), '0 Übungen ausgewählt');
  assert.equal(filter.auswahlText(1), '1 Übung ausgewählt');
  assert.equal(ansichten.auswahlText(2), '2 Übungen ausgewählt');
  assert.equal(ansichten.titelFehler('abc', 0, 3), '');
  assert.equal(ansichten.titelFehler('abc', 1, 7), '');
  assert.equal(ansichten.titelFehler('abc', 1, 6), 'Bitte den Titel kürzen.');
});

test('Korboperationen arbeiten auf einer Kopie und entfernen oder verschieben', () => {
  const original = [{id: 'a'}, {id: 'b'}, {id: 'c'}];
  assert.deepEqual(katalog.verschieben(original, 0, 1).map(item => item.id), ['b', 'a', 'c']);
  assert.deepEqual(katalog.verschieben(original, 1, 0).map(item => item.id), ['a', 'c']);
  assert.deepEqual(original.map(item => item.id), ['a', 'b', 'c']);
});

test('Katalogfilter und Dauertext sind unabhängig vom DOM prüfbar', () => {
  const favoriten = new Set(['a']);
  const zuletzt = new Set(['b']);
  assert.equal(katalog.katalogSichtbar('', [], favoriten, zuletzt), true);
  assert.equal(katalog.katalogSichtbar('favoriten', ['a'], favoriten, zuletzt), true);
  assert.equal(katalog.katalogSichtbar('favoriten', ['b'], favoriten, zuletzt), false);
  assert.equal(katalog.katalogSichtbar('zuletzt', ['b'], favoriten, zuletzt), true);
  assert.equal(katalog.katalogSichtbar('zuletzt', ['a'], favoriten, zuletzt), false);
  assert.equal(katalog.dauerText(30), 'Pro Runde ca. 30 s');
  assert.equal(katalog.dauerText(90), 'Pro Runde ca. 2 min');
});

test('Escaping und Fragment-Token bleiben reine Funktionen', () => {
  assert.equal(classroom.esc('<b>&"\''), '&lt;b&gt;&amp;&quot;&#39;');
  assert.equal(classroom.tokenAusHash('#cr=a%20b&x=1'), 'a b');
  assert.equal(classroom.tokenAusHash('#x=1'), null);
  assert.equal(classroom.codeLaengeAusWert(' AB-CD 12 '), 6);
});

test('Übungs-URLs bleiben auf Origin und erlaubte Player-Pfade beschränkt', () => {
  const origin = 'https://classroom.example.org';
  const allowed = path => classroom.istErlaubteUebungUrl(new URL(path, origin), origin);
  assert.equal(allowed('/klasse-05/apps/m5_mal.html?modus=test'), true);
  assert.equal(allowed('/klasse-katalog/apps/a_1.html'), true);
  assert.equal(allowed('/classroom/test/klasse-05/test-1'), true);
  assert.equal(allowed('/klasse-05/apps/../secret.html'), false);
  assert.equal(allowed('/classroom/test/klasse-05/../secret'), false);
  assert.equal(classroom.istErlaubteUebungUrl(new URL('/klasse-05/apps/m5_mal.html', 'https://evil.example'), origin), false);
});

test('Portal-Entwürfe und Dateigrößen lassen sich mit injiziertem Speicher prüfen', () => {
  const values = new Map();
  const storage = {
    getItem: key => values.has(key) ? values.get(key) : null,
    setItem: (key, value) => values.set(key, value),
    removeItem: key => values.delete(key)
  };
  portal.schreibeEntwurf(storage, 'auftrag:1', 'Antwort');
  assert.equal(portal.leseEntwurf(storage, 'auftrag:1'), 'Antwort');
  assert.equal(values.has('om-entwurf-auftrag:1'), true);
  portal.schreibeEntwurf(storage, 'auftrag:1', '');
  assert.equal(portal.leseEntwurf(storage, 'auftrag:1'), null);
  assert.equal(portal.leseEntwurf(null, 'auftrag:1'), null);
  assert.equal(portal.dateiZuGross({files: [{size: 5}]}, 5), false);
  assert.equal(portal.dateiZuGross({files: [{size: 6}]}, 5), true);
  assert.equal(portal.dateiZuGross({files: []}, 5), false);
});

console.log(count + ' weitere JavaScript-Tests bestanden');
