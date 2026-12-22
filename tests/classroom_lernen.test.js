'use strict';
const assert = require('node:assert/strict');
const learning = require('../src/classroom_frontend/static/classroom-lernen.js');

let count = 0;
function test(name, run) {
  run();
  count++;
  console.log('ok ' + count + ' - ' + name);
}

test('Leicht üben lässt die ursprüngliche Query unverändert', () => {
  const query = 'profil=F&beispiel=1&modus=test';
  assert.strictEqual(learning.leichtQuery(query, true), query);
});

test('Leicht üben aus entfernt Beispiele und wechselt nur Profil F zu S', () => {
  const params = new URLSearchParams(learning.leichtQuery('profil=F&beispiel=1&modus=test', false));
  assert.strictEqual(params.get('profil'), 'S');
  assert.strictEqual(params.get('beispiel'), null);
  assert.strictEqual(params.get('modus'), 'test');
  const other = new URLSearchParams(learning.leichtQuery('profil=X&beispiel=1', false));
  assert.strictEqual(other.get('profil'), 'X');
  assert.strictEqual(other.get('beispiel'), null);
});

test('Diagnose sucht aktuellen Schlüssel vor Aliasen und übernimmt die erste Einschätzung', () => {
  const meta = {key: 'klasse-05|neu|bogen', aliases: ['klasse-05|alt|bogen', 'klasse-05|2026-12-09|bogen']};
  const stored = {
    'klasse-05|alt|bogen': {'1': 'ueben'},
    'klasse-05|alt|bogen|erst': {'1': 'ok'},
    'klasse-05|2026-12-09|bogen': {'2': 'ok'}
  };
  assert.deepStrictEqual(learning.findStored(stored, meta), {
    key: 'klasse-05|alt|bogen', value: {'1': 'ueben'}, erst: {'1': 'ok'}
  });
  stored[meta.key] = {'2': 'ueben'};
  assert.deepStrictEqual(learning.findStored(stored, meta).value, {'2': 'ueben'});
});

test('Erste Diagnose bleibt bei Änderung erhalten und wird nicht überschrieben', () => {
  const key = 'klasse-05|neu|bogen';
  const changed = learning.firstEstimate({[key]: {'1': 'ok'}}, key, {'1': 'ueben'});
  assert.deepStrictEqual(changed[key + '|erst'], {'1': 'ok'});
  const again = learning.firstEstimate(changed, key, {'1': 'ok'});
  assert.deepStrictEqual(again[key + '|erst'], {'1': 'ok'});
  const same = learning.firstEstimate({[key]: {'1': 'ok'}}, key, {'1': 'ok'});
  assert.strictEqual(same[key + '|erst'], undefined);
});

test('HTTP-Fehler behalten den Status für eine verständliche Fehlermeldung', () => {
  assert.strictEqual(learning.httpError(503).status, 503);
});

test('Zugangsfehler unterscheiden Code, Material, Wartung und Netzwerk', () => {
  assert.strictEqual(learning.accessErrorMessage(learning.httpError(403)), 'Überprüfe deinen Code.');
  assert.strictEqual(learning.accessErrorMessage(learning.httpError(404)),
    'Dieses Material ist gerade nicht verfügbar.');
  assert.strictEqual(learning.accessErrorMessage(learning.httpError(503)),
    'Material ist gerade vorübergehend nicht verfügbar.');
  assert.strictEqual(learning.accessErrorMessage(new TypeError('fetch failed')),
    'Keine Verbindung. Versuche es erneut.');
});

test('Speicherfehler nennen Netzwerk, abgelaufene Anmeldung und erneuten Versuch', () => {
  assert.strictEqual(learning.saveErrorMessage(new TypeError('fetch failed')),
    'Keine Verbindung. Dein Ergebnis konnte nicht gespeichert werden. Erneut versuchen.');
  assert.strictEqual(learning.saveErrorMessage(learning.httpError(500)),
    'Dein Ergebnis konnte nicht gespeichert werden. Erneut versuchen.');
  assert.strictEqual(learning.saveErrorMessage(learning.httpError(403)),
    'Deine Anmeldung ist abgelaufen. Melde dich erneut an.');
  assert.strictEqual(learning.saveErrorMessage(learning.httpError(500), 'Deine Einschätzung'),
    'Deine Einschätzung konnte nicht gespeichert werden. Erneut versuchen.');
});

console.log(count + ' JavaScript-Tests bestanden');
