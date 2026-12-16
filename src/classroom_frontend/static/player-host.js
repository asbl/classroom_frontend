/* player-host.js — Browser-Adapter des Classroom-Hosts für den Player-Vertrag v1 (Phase 3).
   Öffnet das Material im iframe, empfängt postMessage der App und schickt sie als
   Roh-Nachricht an POST /api/player/legacy (Übersetzung server-seitig via adapters.py).
   Vertrags-Events (protocol classroom.player/1) gehen an POST /api/player/events.
   Absenderprüfung: Origin muss gleich und Quelle das eigene iframe sein. */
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
      if (!res || !res.ok) { onStatus && onStatus('Versuch konnte nicht gestartet werden.'); return null; }
      const launch = await res.json();
      const zustand = { frame, attemptId: launch.attempt_id, api, onStatus };
      zustand.listener = (event) => {
        if (event.origin !== g.location.origin || event.source !== frame.contentWindow) return;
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
      try {
        await zustand.api(path, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(body)
        });
      } catch (e) { /* offline: die App puffert lokal, der nächste Start meldet nach. */ }
    },

    /** Beendet den Versuch: Listener abmelden, Verbindung zum iframe schließen. */
    stop() {
      const aktiv = host.aktiv;
      if (!aktiv) return;
      g.removeEventListener('message', aktiv.listener);
      host.aktiv = null;
    }
  };

  g.PlayerHost = host;
})(typeof window !== 'undefined' ? window : this);
