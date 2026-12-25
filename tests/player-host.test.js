'use strict';
const assert = require('node:assert/strict');
const {istLegacy, istVertrag, istXapi, host} = require('../src/classroom_frontend/static/player-host.js');

assert.equal(istLegacy(null), false);
assert.equal(istLegacy({type: 'ggs-lernapp-result'}), true);
assert.equal(istLegacy({v: 1, type: 'nachricht'}), true);
assert.equal(istLegacy({v: 2, type: 'nachricht'}), false);
assert.equal(istVertrag({protocol: 'classroom.player/1'}), true);
assert.equal(istVertrag({protocol: 'anderes/1'}), false);
assert.equal(istXapi({verb: {id: 'x'}, object: {id: 'y'}}), true);
assert.equal(istXapi({verb: 'x', object: {id: 'y'}}), false);

async function main() {
  let calls = 0;
  const retry = {
    queue: [{path: '/api/player/events', body: {events: []}}],
    sendet: false,
    nochEinmal: false,
    api: async () => ({status: ++calls === 1 ? 500 : 200})
  };
  await host._flush(retry, false);
  assert.equal(retry.queue.length, 1, 'Serverfehler bleibt in der Warteschlange');
  await host._flush(retry, false);
  assert.equal(retry.queue.length, 0, 'nach einem erneuten Versuch ist die Queue leer');
  assert.equal(calls, 2);

  let rejectedCalls = 0;
  const rejected = {
    queue: [{path: '/api/player/events', body: {events: []}}],
    sendet: false,
    nochEinmal: false,
    api: async () => { rejectedCalls++; return {status: 400}; }
  };
  await host._flush(rejected, false);
  assert.equal(rejected.queue.length, 0, 'fachliche Ablehnung wird nicht wiederholt');
  assert.equal(rejectedCalls, 1);

  const offline = {
    queue: [{path: '/api/player/events', body: {events: []}}],
    sendet: false,
    nochEinmal: false,
    api: async () => { throw new TypeError('offline'); }
  };
  await host._flush(offline, false);
  assert.equal(offline.queue.length, 1, 'Netzwerkfehler bleibt für den nächsten Flush erhalten');
  console.log('Player-Host: JavaScript-Tests bestanden');
}

main().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
