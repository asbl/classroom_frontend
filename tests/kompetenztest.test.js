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
console.log('Kompetenztest-Oberfläche: JavaScript-Tests bestanden');
