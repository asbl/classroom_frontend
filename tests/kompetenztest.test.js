'use strict';
const assert = require('node:assert/strict');
const {zerlegen, kurve, leereFelder, gesamt} = require('../src/classroom_frontend/static/classroom-test.js');

assert.deepEqual(zerlegen('2^{5} und frac{1}{x} mit `a_b` **fett**\nEnde'), [['text', '2'], ['sup', '5'], ['text', ' und '],
  ['bruch', '1', 'x'], ['text', ' mit '], ['code', 'a_b'], ['text', ' '], ['b', 'fett'], ['br'], ['text', 'Ende']]);
assert.deepEqual(zerlegen('<b>'), [['text', '<b>']]);

const hyperbel = kurve({a: 1, n: -1, h: 1, k: 2}, [-3, 5], [-2, 6]);
assert.equal(hyperbel.length, 2, 'an der Polstelle getrennt');
assert.ok(hyperbel[0].every(([x]) => x < 1) && hyperbel[1].every(([x]) => x > 1));
assert.ok(hyperbel.flat().every(([x, y]) => Number.isFinite(x) && Number.isFinite(y)));
assert.equal(kurve({a: 2, n: 3, h: 0, k: 0}, [-3, 3], [-3, 3]).length, 1);

assert.equal(leereFelder({a: ['1', ''], b: [], c: [null, 0], d: [2]}), 3);
assert.deepEqual(gesamt({a: {richtig: 2, gesamt: 3, bestanden: false}, b: {richtig: 4, gesamt: 4, bestanden: true}}),
  {richtig: 6, gesamt: 7, bestanden: 1, kompetenzen: 2});

const {tasten, tippen, uebungslinks} = require('../src/classroom_frontend/static/classroom-test.js');
assert.ok(['−', '/', ','].every(t => tasten('zahl').flat().includes(t)) && !tasten('zahl').flat().includes('^'));
assert.ok(tasten('term').flat().includes('^') && tasten('menge').flat().includes(';'));
assert.deepEqual(tippen('12', 1, 1, '−'), ['1−2', 2]);
assert.deepEqual(tippen('123', 1, 3, '⌫'), ['1', 1]);
assert.deepEqual(tippen('123', 0, 0, '⌫'), ['123', 0]);
assert.deepEqual(tippen('12', 0, 0, '◀'), ['12', 0]);
assert.deepEqual(tippen('12', 2, 2, '▶'), ['12', 2]);
const link = (href, bestanden = false) => ({bestanden, ueben: {href, titel: href}});
assert.deepEqual(uebungslinks([link('a', true), link('b'), {bestanden: false}, link('b'), link('c'), link('d')]), [['b', 'b'], ['c', 'c']]);
console.log('Kompetenztest-Oberfläche: JavaScript-Tests bestanden');
