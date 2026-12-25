/* player-host.js — Browser-Adapter des Classroom-Hosts für den Player-Vertrag v1 (Phase 3).
   Öffnet das Material im iframe, empfängt postMessage der App und schickt sie als
   Roh-Nachricht an POST /api/player/legacy (Übersetzung server-seitig via adapters.py).
   Vertrags-Events (protocol classroom.player/1) gehen an POST /api/player/events.
   Absenderprüfung: Quelle muss das eigene iframe sein. Lernapps in der Sandbox haben die Herkunft „null“. */
(function (g) {
  'use strict';

  function istLegacy(d) {
    return !!d && typeof d === 'object' &&
      (d.type === 'ggs-lernapp-result' || (d.v === 1 && typeof d.type === 'string'));
  }
  function istVertrag(d) {
    return !!d && typeof d === 'object' && d.protocol === 'classroom.player/1';
  }
  function istXapi(d) {
    return !!d && typeof d === 'object' && !!d.verb && typeof d.verb === 'object' && !!d.object;
  }

  const host = {
    aktiv: null,   // { frame, attempt_id, listener, api }

    /** Startet einen Versuch: Legt den Attempt an und hört auf Nachrichten des iframe. */
    async start(frame, api, pos, href, onStatus) {
      host.stop();
      const res = await api('/api/player/attempts', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ pos, href })
      });
      if (!res || !res.ok) { onStatus && onStatus('Die Übung zählt gerade nicht mit. Schließe sie und öffne sie noch einmal.'); return null; }
      const launch = await res.json();
      if (!frame.isConnected) return null;
      const zustand = { frame, attemptId: launch.attempt_id, api, onStatus, queue: [], sendet: false, nochEinmal: false };
      zustand.beacon = () => { if (zustand.queue.length) host._flush(zustand, true); };
      g.addEventListener('pagehide', zustand.beacon);
      zustand.online = () => host._flush(zustand, false);
      g.addEventListener('online', zustand.online);
      zustand.listener = (event) => {
        if (![g.location.origin, 'null'].includes(event.origin) || event.source !== frame.contentWindow) return;
        const d = event.data;
        if (istLegacy(d)) host._senden(zustand, '/api/player/legacy', { attempt_id: zustand.attemptId, messages: [d] });
        else if (istVertrag(d)) host._senden(zustand, '/api/player/events', { attempt_id: zustand.attemptId, events: [d] });
        else if (istXapi(d)) host._senden(zustand, '/api/player/xapi', { attempt_id: zustand.attemptId, statements: [d] });
      };
      g.addEventListener('message', zustand.listener);
      host.aktiv = zustand;
      return launch;
    },

    async _senden(zustand, path, body) {
      zustand.queue.push({ path, body });
      await host._flush(zustand, false);
    },

    /** Sendet die Warteschlange; bei keepalive (pagehide) überlebt der Request das Tab-Ende.
     *  Fehlgeschlagene Nachrichten bleiben in der Queue und werden beim nächsten
     *  Flush (neue Nachricht, 'online', Sichtbarkeit) erneut versucht. */
    async _flush(zustand, keepalive) {
      if (zustand.sendet) { zustand.nochEinmal = true; return; }
      zustand.sendet = true;
      try {
        while (zustand.queue.length) {
          const item = zustand.queue[0];
          try {
            const res = await zustand.api(item.path, {
              method: 'POST',
              keepalive: keepalive,
              headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify(item.body)
            });
            if (!res || (res.status >= 500)) break;   // Serverfehler: später erneut
            zustand.queue.shift();                    // 4xx: fachlich abgelehnt, nicht wiederholen
          } catch (e) {
            break;                                    // offline: Queue behalten
          }
        }
      } finally {
        zustand.sendet = false;
        if (zustand.nochEinmal) { zustand.nochEinmal = false; await host._flush(zustand, keepalive); }
      }
    },

    /** Beendet den Versuch: Listener abmelden, Queue mit keepalive leer senden. */
    stop() {
      const aktiv = host.aktiv;
      if (!aktiv) return;
      g.removeEventListener('message', aktiv.listener);
      g.removeEventListener('pagehide', aktiv.beacon);
      g.removeEventListener('online', aktiv.online);
      host.aktiv = null;
      if (aktiv.queue.length) host._flush(aktiv, true);
    }
  };

  if (typeof module !== 'undefined' && module.exports) {
    module.exports = {istLegacy, istVertrag, istXapi, host};
  }
  if (typeof window !== 'undefined') g.PlayerHost = host;
})(typeof window !== 'undefined' ? window : globalThis);
