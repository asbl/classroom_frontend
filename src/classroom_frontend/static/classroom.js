/* classroom.js — Schüleransicht eines Classroom-Auftrags.
   Beitritt per Auftragscode + Pseudonym (POST /api/classroom/beitreten) oder direkt per
   LTI-Redirect (#cr=<ticket>; das Fragment sieht der Server nie). Das Ticket liegt im
   sessionStorage und wird als Bearer an die Classroom-API geschickt. Gemeldet wird nur
   der aggregierte Fortschritt (Status + Zähler), nie Rohantworten. */
(function () {
  'use strict';
  var g = window;
  var TOKEN_KEY = 'om-cr-token';
  var sitzung = { token: '', offen: [] };
  var sendet = false;
  var STATUS_LABEL = { offen: 'Offen', in_arbeit: 'In Arbeit', erledigt: 'Erledigt' };

  function $(id) { return g.document.getElementById(id); }
  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }
  function status(text) { $('status').textContent = text || ''; }

  function tokenAusHash() {
    var m = /(?:^|[#&])cr=([^&]*)/.exec(g.location.hash || '');
    return m ? decodeURIComponent(m[1]) : null;
  }
  function sichern() {
    try {
      if (sitzung.token) g.sessionStorage.setItem(TOKEN_KEY, JSON.stringify(sitzung));
      else g.sessionStorage.removeItem(TOKEN_KEY);
    } catch (e) { /* Die Sitzung bleibt im Arbeitsspeicher. */ }
  }
  function tokenSpeichern(t) {
    sitzung = { token: t, offen: [] };
    sendet = false;
    $('erneut').hidden = true;
    sichern();
  }
  function tokenLaden() {
    var t = tokenAusHash();
    try {
      var raw = g.sessionStorage.getItem(TOKEN_KEY);
      if (raw && raw.startsWith('{')) {
        var saved = JSON.parse(raw);
        if (typeof saved.token === 'string' && Array.isArray(saved.offen)) sitzung = saved;
      } else if (raw) sitzung.token = raw;
    } catch (e) { /* Ohne gespeicherte Sitzung starten. */ }
    if (t) {
      if (t !== sitzung.token) tokenSpeichern(t);
      history.replaceState(null, '', g.location.pathname);
    }
    return sitzung.token;
  }

  async function api(path, options) {
    options = options || {};
    var aktiv = sitzung;
    options.headers = Object.assign({ 'Authorization': 'Bearer ' + aktiv.token }, options.headers || {});
    var res = await g.fetch(path, options);
    if (aktiv !== sitzung) return null;
    if (res.status === 401 || res.status === 410) {
      tokenSpeichern(''); zeigeBeitritt(); status('Sitzung abgelaufen. Bitte erneut beitreten.'); return null;
    }
    return res;
  }

  function zeigeBeitritt() {
    $('uebung').close();
    $('beitritt').hidden = false;
    $('auftrag').hidden = true;
    $('vergessen').hidden = true;
    status('');
  }

  function zeigeAuftrag(data) {
    $('beitritt').hidden = true;
    $('auftrag').hidden = false;
    $('vergessen').hidden = false;
    $('auftrag-titel').textContent = data.auftrag.titel;
    $('mein-pseudonym').textContent = data.pseudonym;
    $('zugang').textContent = data.quelle === 'lti' ? 'Über Moodle zugeordnet' : 'Freies Üben · Pseudonym ohne Identitätsnachweis';
    $('auftrag-ablauf').textContent = data.auftrag.expires;
    var done = {};
    (data.fortschritt || []).forEach(function (f) { done[f.pos] = f; });
    var ol = $('positionen');
    ol.innerHTML = '';
    data.auftrag.positionen.forEach(function (p, i) {
      var li = g.document.createElement('li');
      var f = done[i] || { status: 'offen', zaehler: {} };
      li.className = 'position st-' + f.status;
      li.innerHTML =
        '<div class="pos-kopf"><a class="pos-titel" href="' + esc(p.href) + '" target="_blank" rel="noopener">' +
          esc(p.titel) + '</a> <span class="pos-status">' + esc(STATUS_LABEL[f.status] || f.status) + '</span></div>' +
        (Object.keys(f.zaehler || {}).length
          ? '<div class="pos-zaehler">' + esc(Object.keys(f.zaehler).filter(key => !['fehler', 'ms'].includes(key)).map(function (k) { return k + ': ' + f.zaehler[k]; }).join(' · ')) + '</div>'
          : '') +
        '<div class="pos-aktionen">' +
          ['in_arbeit', 'erledigt'].map(function (st) {
            return '<button type="button" class="pos-knopf' + (f.status === st ? ' aktiv' : '') +
              '" data-pos="' + i + '" data-status="' + st + '">' + esc(STATUS_LABEL[st]) + '</button>';
          }).join('') +
        '</div>';
      const form = g.document.createElement('form');
      form.innerHTML = '<fieldset><legend>Wie war diese Übung?</legend>' +
        '<input maxlength="280" aria-label="Optionaler Kommentar" placeholder="Optional, keine Namen"> ' +
        [['hilfreich', 'Passt'], ['zu-schwer', 'Zu schwer'], ['unklar', 'Erklärung unklar'], ['technik', 'Technik kaputt']].map(([wert, text]) => {
          const gewaehlt = (f.grund || f.feedback) === wert;
          return `<button type="submit" value="${wert}" aria-pressed="${gewaehlt}">${gewaehlt ? '✓ ' : ''}${text}</button>`;
        }).join(' ') + '</fieldset>';
      form.addEventListener('submit', event => {
        event.preventDefault();
        if (event.submitter) meldung(i, f.status, null, null,
          { ...(event.submitter.value === 'hilfreich' ? { wert: 'hilfreich' } : { wert: 'nicht-hilfreich', grund: event.submitter.value }),
            text: form.querySelector('input').value });
      });
      li.appendChild(form);
      ol.appendChild(li);
      li.querySelector('.pos-titel').addEventListener('click', function (event) {
        if (event.ctrlKey || event.metaKey || event.shiftKey) return;
        event.preventDefault();
        oeffnen(p, i, f.status);
      });
    });
    ol.querySelectorAll('.pos-knopf').forEach(function (knopf) {
      knopf.addEventListener('click', function () { meldung(knopf.dataset.pos, knopf.dataset.status); });
    });
    status('');
  }

  function oeffnen(position, index, stand) {
    const url = new URL(position.href, location.href);
    if (url.origin !== location.origin || !(/^\/klasse-(?:katalog|\d{2})\/apps\/[a-z0-9_]+\.html$/.test(url.pathname) ||
        /^\/classroom\/test\/klasse-(?:katalog|\d{2})\/[a-z0-9-]+$/.test(url.pathname))) return;
    const dialog = $('uebung');
    const frame = document.createElement('iframe');
    const aktiv = sitzung;
    frame.title = position.titel;
    frame.referrerPolicy = 'no-referrer';
    url.searchParams.set('embed', '1');
    // pos adressiert nur die Testseite; die Player-Prüfung erhält die vollständige
    // Materialadresse ohne diesen zusätzlichen Navigationsparameter.
    const playerHref = url.pathname + url.search;
    const istTest = /^\/classroom\/test\//.test(url.pathname);
    if (istTest) {
      // Die Position bindet das Ticket serverseitig an genau diese Auftragsübung.
      url.searchParams.set('pos', String(index));
      // Nur die eigene Testseite erhält das bereits vorhandene Schüler-Ticket im Fragment.
      // Fragmente werden nicht an den Server gesendet; classroom-test.js entfernt es sofort.
      if (aktiv.token) url.hash = 'cr=' + encodeURIComponent(aktiv.token);
    }
    $('rundenstatus').textContent = '';
    frame.onload = () => {
      const fenster = frame.contentWindow;
      const engine = fenster.LA || fenster.IA || fenster.ClassroomTest;
      if (!engine?.ext?.register) {
        $('rundenstatus').textContent = 'Bitte Status nach dem Üben selbst setzen.';
        return;
      }
      engine.ext.register({ name: 'classroom', round(summary, context) {
        if (!dialog.open || !frame.isConnected || aktiv !== sitzung || frame.contentWindow !== fenster) return;
        const { total, correct } = summary;
        const geloest = fenster.LA ? context.round.entries.filter(entry => !entry.rep && entry.ok).length
          : correct + summary.withHelp;
        if (![total, correct, geloest].every(Number.isSafeInteger) || total < 1 || total > 100000 ||
            correct < 0 || correct > geloest || geloest > total) return;
        const entries = context.round?.entries ?? context.shell?.round?.entries ?? [];
        const counts = new Map();
        for (const entry of entries) {
          if (!Array.isArray(entry.err)) continue;
          for (const code of entry.err.slice(0, 10)) {
            if (typeof code === 'string' && /^[A-Z][A-Z0-9_]{0,39}$/.test(code)) {
              counts.set(code, (counts.get(code) || 0) + 1);
            }
          }
        }
        const vollstaendig = entries.filter(entry => !entry.rep).length === total;
        const gewertet = vollstaendig ? entries : [];
        const zeiten = gewertet.map(entry => entry.ms);
        const ms = vollstaendig && zeiten.every(wert => Number.isFinite(wert) && wert >= 0)
          ? Math.round(zeiten.reduce((summe, wert) => summe + Math.min(wert, 21600000), 0)) : undefined;
        const bearbeitet = vollstaendig ? entries.length : total;
        const richtig = vollstaendig ? entries.filter(entry => entry.ok).length : geloest;
        const selbst = vollstaendig ? entries.filter(entry => entry.ok && !entry.hint).length : correct;
        meldung(index, 'erledigt', { bearbeitet, geloest: richtig, selbst, falsch: bearbeitet - richtig, ms,
          wiederholungen: bearbeitet - total },
          counts.size ? Object.fromEntries([...counts].slice(0, 40)) : undefined);
        $('rundenstatus').textContent = `${geloest} von ${total} richtig · ${correct} selbstständig`;
      }});
    };
    frame.src = url.href;
    dialog.append(frame);
    dialog.addEventListener('close', () => { if (g.PlayerHost) g.PlayerHost.stop(); frame.remove(); }, { once: true });
    dialog.showModal();
    if (g.PlayerHost) {
      g.PlayerHost.start(frame, api, index, playerHref,
        (t) => { $('rundenstatus').textContent = t; });
    }
    if (stand === 'offen' && !aktiv.offen.some(item => item.pos === index)) meldung(index, 'in_arbeit');
  }

  function meldung(pos, st, zaehler, fehler, feedback) {
    const item = { pos: Number(pos), status: st };
    if (zaehler) {
      const { ms, wiederholungen, ...ergebnis } = zaehler;
      if (wiederholungen) item.wiederholungen = wiederholungen;
      item.zaehler = ergebnis;
      if (ms !== undefined) item.ms = ms;
      item.runde = Array.from(g.crypto.getRandomValues(new Uint8Array(16)),
        byte => byte.toString(16).padStart(2, '0')).join('');
    }
    if (fehler) item.fehler = fehler;
    if (feedback) item.feedback = feedback;
    if (!zaehler && !feedback) {
      sitzung.offen = sitzung.offen.filter(alt => alt.pos !== item.pos || alt.zaehler || alt.feedback);
    }
    sitzung.offen.push(item);
    sichern();
    synchronisieren();
  }

  async function synchronisieren() {
    if (sendet || !sitzung.token) return;
    var aktiv = sitzung;
    sendet = true;
    $('erneut').hidden = true;
    try {
      do {
        while (aktiv.offen.length) {
          status('Melde Fortschritt …');
          var item = aktiv.offen[0];
          var res = await api('/api/classroom/fortschritt', {
            method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(item)
          });
          if (!res || aktiv !== sitzung) return;
          if (!res.ok) throw new Error('HTTP ' + res.status);
          if (aktiv.offen[0] === item) aktiv.offen.shift();
          sichern();
        }
        status('Lade Auftrag …');
        var auftrag = await api('/api/classroom/auftrag', { cache: 'no-store' });
        if (!auftrag || aktiv !== sitzung) return;
        if (!auftrag.ok) throw new Error('HTTP ' + auftrag.status);
        var data = await auftrag.json();
        if (aktiv !== sitzung) return;
      } while (aktiv.offen.length);
      zeigeAuftrag(data);
    } catch (e) {
      if (aktiv !== sitzung) return;
      $('erneut').hidden = false;
      status(aktiv.offen.length ? 'Fortschritt noch nicht gesendet. Lass diesen Tab geöffnet.' : 'Auftrag konnte nicht geladen werden.');
    } finally {
      if (aktiv === sitzung) sendet = false;
    }
  }

  async function beitritt(ev) {
    ev.preventDefault();
    status('Trete bei …');
    var code = $('code-input').value, pseudonym = $('pseudonym-input').value;
    try {
      var res = await g.fetch('/api/classroom/beitreten', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ code: code, pseudonym: pseudonym })
      });
      var data = await res.json().catch(function () { return {}; });
      if (!res.ok) { status(data.detail || 'Beitritt fehlgeschlagen (' + res.status + ').'); return; }
      tokenSpeichern(data.token);
      zeigeAuftrag(data);
    } catch (e) {
      status('Netzfehler — bitte erneut versuchen.');
    }
  }

  function init() {
    $('beitritt-form').addEventListener('submit', beitritt);
    $('vergessen').addEventListener('click', function () { tokenSpeichern(''); zeigeBeitritt(); });
    $('erneut').addEventListener('click', synchronisieren);
    g.addEventListener('online', synchronisieren);
    if (tokenLaden()) { synchronisieren(); } else { zeigeBeitritt(); }
  }

  if (g.document.readyState === 'loading') g.document.addEventListener('DOMContentLoaded', init);
  else init();
})();
