/* classroom.js — Schüleransicht eines Classroom-Auftrags.
   Beitritt per Auftragscode + Pseudonym (POST /api/classroom/beitreten) oder direkt per
   LTI-Redirect (#cr=<ticket>; das Fragment sieht der Server nie). Das Ticket liegt im
   sessionStorage und wird als Bearer an die Classroom-API geschickt. Gemeldet wird nur
   der aggregierte Fortschritt (Status + Zähler), nie Rohantworten. */
(function () {
  'use strict';
  function tokenAusHashWert(hash) {
    var m = /(?:^|[#&])cr=([^&]*)/.exec(hash || '');
    return m ? decodeURIComponent(m[1]) : null;
  }

  function codeLaengeAusWert(wert) {
    return String(wert == null ? '' : wert).replace(/[\s-]/g, '').length;
  }

  function istErlaubteUebungUrl(url, origin) {
    return url.origin === origin && (
      /^\/klasse-(?:katalog|\d{2})\/apps\/[a-z0-9_]+\.html$/.test(url.pathname) ||
      /^\/classroom\/test\/klasse-(?:katalog|\d{2})\/[a-z0-9-]+$/.test(url.pathname));
  }

  if (typeof module !== 'undefined' && module.exports) {
    module.exports = {esc, tokenAusHash: tokenAusHashWert, codeLaengeAusWert, istErlaubteUebungUrl};
  }
  if (typeof window === 'undefined') return;

  var g = window;
  var TOKEN_KEY = 'om-cr-token';
  var sitzung = { token: '', offen: [] };
  var sendet = false;
  var STATUS_LABEL = { offen: 'Offen', in_arbeit: 'Angefangen', erledigt: 'Fertig' };

  function $(id) { return g.document.getElementById(id); }
  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }
  function status(text, fehler = false) {
    for (const id of ['status', 'speicher']) {
      $(id).textContent = text;
      $(id).classList.toggle('fehler', fehler);
    }
  }

  function tokenAusHash() {
    return tokenAusHashWert(g.location.hash);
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
      if (t !== sitzung.token && (!sitzung.offen.length ||
          g.confirm('Auftrag wechseln und ungesendete Ergebnisse verwerfen?'))) tokenSpeichern(t);
      history.replaceState(null, '', g.location.pathname);
    }
  }

  async function api(path, options) {
    options = options || {};
    var aktiv = sitzung;
    options.headers = Object.assign({ 'Authorization': 'Bearer ' + aktiv.token }, options.headers || {});
    var res = await g.fetch(path, options);
    if (aktiv !== sitzung) return null;
    if (res.status === 401 || res.status === 410) {
      tokenSpeichern(''); zeigeBeitritt(); status('Deine Anmeldung ist abgelaufen. Gib deinen Code noch einmal ein.'); return null;
    }
    return res;
  }

  function zeigeBeitritt() {
    nachSchliessen = null;
    $('uebung').close();
    $('positionen').replaceChildren();
    $('beitritt-form').reset();
    gruppe = vergeben = false;
    zugangsart();
    $('code-fehler').textContent = $('pseudonym-fehler').textContent = '';
    aktuell = null;
    $('beitritt').hidden = false;
    $('auftrag').hidden = true;
    $('vergessen').hidden = true;
    status('');
  }

  function feedbackForm(i, stand_) {
    const wert = stand_?.grund || stand_?.feedback;
    const form = document.createElement('form');
    form.innerHTML = '<fieldset><legend>Wie war diese Übung?</legend><div class="zeile">' +
      '<input maxlength="280" aria-label="Optionaler Kommentar" placeholder="Optional, keine Namen">' +
      [['hilfreich', 'Passt'], ['zu-schwer', 'Zu schwer'], ['unklar', 'Erklärung unklar'], ['technik', 'Technik kaputt']].map(([v, text]) =>
        `<button type="button" value="${v}" aria-pressed="${wert === v}">${text}</button>`).join('') +
      '</div><small role="status"></small></fieldset>';
    const buttons = [...form.querySelectorAll('button')];
    const senden = vote => {
      meldung(i, stand(i), null, null, {
        ...(vote === 'hilfreich' ? { wert: vote } : { wert: 'nicht-hilfreich', grund: vote }),
        text: form.querySelector('input').value });
      for (const button of buttons) button.setAttribute('aria-pressed', button.value === vote);
    };
    for (const button of buttons) button.onclick = () => senden(button.value);
    // Enter im Kommentarfeld wählt nie selbst eine Bewertung aus.
    form.onsubmit = event => {
      event.preventDefault();
      const gewaehlt = buttons.find(button => button.getAttribute('aria-pressed') === 'true');
      if (gewaehlt) senden(gewaehlt.value);
      form.querySelector('[role=status]').textContent = gewaehlt
        ? 'Danke, dein Kommentar wird gesendet.'
        : 'Tippe auf eine Antwort. Dann wird dein Kommentar mitgeschickt.';
    };
    return form;
  }

  let aktuell, fokus, nachSchliessen;
  function stand(i) {
    return sitzung.offen.findLast(item => item.pos === i)?.status ||
      aktuell.fortschritt?.find(f => f.pos === i)?.status || 'offen';
  }
  function naechste(ohne = -1) {
    const pos = aktuell.auftrag.positionen;
    for (const status of ['in_arbeit', 'offen']) {
      const index = pos.findIndex((_, i) => i !== ohne && stand(i) === status);
      if (index >= 0) return index;
    }
    return -1;
  }
  function zeigeAuftrag(data) {
    const neu = $('auftrag').hidden;
    aktuell = data;
    $('beitritt').hidden = true;
    $('auftrag').hidden = false;
    $('vergessen').hidden = false;
    $('auftrag-titel').textContent = data.auftrag.titel;
    $('portal-link').hidden = data.quelle !== 'gruppe';
    $('mein-pseudonym').textContent = data.pseudonym;
    $('rueckkehr').hidden = !data.rueckkehrcode;
    $('mein-rueckkehrcode').textContent = data.rueckkehrcode || '';
    $('zugang').textContent = data.quelle === 'lti' ? 'Moodle' : data.quelle === 'gruppe' ? 'Lerngruppe' : 'Freies Üben';
    $('auftrag-ablauf').textContent = data.auftrag.expires.split('-').reverse().join('.');
    const pos = data.auftrag.positionen;
    const fertig = pos.filter((_, i) => stand(i) === 'erledigt').length;
    $('stand').textContent = fertig === pos.length ? 'Alle Übungen fertig!' : fertig + ' von ' + pos.length + ' Übungen fertig';
    $('fortschritt').max = pos.length;
    $('fortschritt').value = fertig;
    const ol = $('positionen');
    const ziel = naechste();
    const labels = { offen: 'Anfangen', in_arbeit: 'Weitermachen', erledigt: 'Noch einmal' };
    pos.forEach((p, i) => {
      const f = data.fortschritt?.find(v => v.pos === i) || {};
      const st = stand(i);
      let li = ol.children[i];
      if (!li) {
        li = document.createElement('li');
        li.innerHTML = `<div class="zeile"><strong>${i+1}. ${esc(p.titel)}</strong>
          <span class="marke"></span><a target="_blank" rel="noopener" href="${esc(p.href)}"></a></div>
          <div class="ergebnis"></div><details><summary>Status ändern</summary>
          <button data-status="in_arbeit">Angefangen</button> <button data-status="erledigt">Fertig</button></details>`;
        li.querySelector('a').onclick = event => {
          if (event.ctrlKey || event.metaKey || event.shiftKey) return;
          event.preventDefault();
          oeffnen(p, i, stand(i));
        };
        for (const b of li.querySelectorAll('button')) b.onclick = () => meldung(i, b.dataset.status);
        ol.append(li);
      }
      li.className = st + (i === ziel ? ' aktuell' : '');
      li.querySelector('.marke').textContent = (st === 'erledigt' ? '✓ ' : '') + STATUS_LABEL[st];
      const link = li.querySelector('a');
      link.className = 'start' + (i === ziel ? ' primaer' : '');
      link.textContent = labels[st] + (i === ziel ? ' →' : '');
      link.setAttribute('aria-label', labels[st] + ' – ' + p.titel);
      const z = f.zaehler;
      li.querySelector('.ergebnis').textContent = z?.bearbeitet != null ?
        z.geloest + ' von ' + z.bearbeitet + ' richtig' + (z.selbst != null ? ' · ' + z.selbst + ' selbstständig' : '') : '';
      for (const b of li.querySelectorAll('[data-status]')) b.setAttribute('aria-pressed', b.dataset.status === st);
      const details = li.querySelector('details');
      details.querySelector('summary').textContent = st === 'erledigt' ? 'Wie war’s? · Status' : 'Status ändern';
      if (st === 'erledigt' && !details.querySelector('form')) details.append(feedbackForm(i, f));
      if (st !== 'erledigt') details.querySelector('form')?.remove();
      for (const b of details.querySelectorAll('form button')) b.setAttribute('aria-pressed', b.value === (f.grund || f.feedback));
    });
    if (neu) $('auftrag-titel').focus();
    if (!sitzung.offen.length) status('Gespeichert');
  }

  function oeffnen(position, index, vorher) {
    const url = new URL(position.href, location.href);
    if (!istErlaubteUebungUrl(url, location.origin)) {
      status('Diese Übung kann hier nicht geöffnet werden. Bitte frag deine Lehrkraft.', true);
      return;
    }
    const dialog = $('uebung');
    fokus = index;
    $('weiter').hidden = $('wiederholen').hidden = true;
    $('rundenfeedback').replaceChildren();
    $('wiederholen').onclick = () => { nachSchliessen = index; dialog.close(); };
    $('weiter').onclick = () => { nachSchliessen = naechste(index); };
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
    const gueltig = () => dialog.open && frame.isConnected && aktiv === sitzung;
    const runde = (summary, entries, mathe) => {
      if (!gueltig()) return;
      const { total, correct } = summary;
      const geloest = mathe ? entries.filter(entry => !entry.rep && entry.ok).length
        : correct + summary.withHelp;
      if (![total, correct, geloest].every(Number.isSafeInteger) || total < 1 || total > 100000 ||
          correct < 0 || correct > geloest || geloest > total) return;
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
      $('weiter').hidden = naechste(index) < 0;
      $('wiederholen').hidden = false;
      $('rundenfeedback').replaceChildren(feedbackForm(index, aktuell.fortschritt?.find(f => f.pos === index)));
      $('rundenstatus').textContent = `${geloest} von ${total} richtig · ${correct} selbstständig`;
    };
    const SELBST = 'Bitte Status nach dem Üben selbst setzen.';
    let bereit = false;
    // Lernapps laufen in einer Sandbox und melden Runden als Nachricht. Ihre Angaben gelten als fremde Eingabe.
    const nachricht = ({ source, data }) => {
      if (source !== frame.contentWindow || !data || typeof data !== 'object') return;
      if (data.type === 'classroom-bereit') {
        bereit = true;
        if ($('rundenstatus').textContent === SELBST) $('rundenstatus').textContent = '';
      } else if (data.type === 'classroom-ergebnis' && Array.isArray(data.eintraege) &&
                 Number.isSafeInteger(data.withHelp) && data.eintraege.every(e => e && typeof e === 'object')) {
        runde(data, data.eintraege, data.mathe === true);
      }
    };
    g.addEventListener('message', nachricht);
    frame.onload = () => {
      if (bereit) return;
      const fenster = frame.contentWindow;
      let engine;
      try { engine = fenster.LA || fenster.IA || fenster.ClassroomTest; } catch { /* Sandbox */ }
      if (!engine?.ext?.register) { $('rundenstatus').textContent = SELBST; return; }
      engine.ext.register({ name: 'classroom', round(summary, context) {
        if (frame.contentWindow !== fenster) return;
        runde(summary, context.round?.entries ?? context.shell?.round?.entries ?? [], Boolean(fenster.LA));
      }});
    };
    frame.allow = 'microphone *';
    frame.src = url.href;
    dialog.append(frame);
    dialog.addEventListener('close', () => {
      g.PlayerHost?.stop();
      g.removeEventListener('message', nachricht);
      frame.remove();
      const next = nachSchliessen;
      nachSchliessen = null;
      if (!aktuell) return;
      if (next != null && next >= 0) oeffnen(aktuell.auftrag.positionen[next], next, stand(next));
      else $('positionen').children[fokus]?.querySelector('a').focus();
    }, { once: true });
    dialog.showModal();
    if (g.PlayerHost) {
      g.PlayerHost.start(frame, api, index, playerHref,
        (t) => { if (frame.isConnected) $('rundenstatus').textContent = t; })
        .catch(() => { if (frame.isConnected) $('rundenstatus').textContent = 'Verbindung unterbrochen.'; });
    }
    if (vorher === 'offen' && !aktiv.offen.some(item => item.pos === index)) meldung(index, 'in_arbeit');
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
    if (!feedback) {
      // Der lokale Stand bleibt auch zwischen bestätigtem PUT und dem nächsten GET erhalten.
      aktuell.fortschritt ??= [];
      const laufend = aktuell.fortschritt.find(f => f.pos === item.pos);
      if (laufend) laufend.status = st;
      else aktuell.fortschritt.push({ pos: item.pos, status: st });
    }
    sitzung.offen.push(item);
    sichern();
    zeigeAuftrag(aktuell);
    status('Speichern …');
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
          status('Speichern …');
          var item = aktiv.offen[0];
          var res = await api('/api/classroom/fortschritt', {
            method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(item)
          });
          if (!res || aktiv !== sitzung) return;
          if (!res.ok) throw new Error('HTTP ' + res.status);
          if (aktiv.offen[0] === item) aktiv.offen.shift();
          sichern();
        }
        status('Lädt …');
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
      $('vergessen').hidden = false;
      status(aktiv.offen.length ? 'Nicht gespeichert. Lass diese Seite offen und tippe auf „Erneut versuchen“.' : 'Der Auftrag lädt gerade nicht. Tippe auf „Erneut versuchen“.', true);
    } finally {
      if (aktiv === sitzung) sendet = false;
    }
  }

  // Codes von der Tafel haben 6, Codes von der Karte 12 Zeichen.
  function codeLaenge() { return codeLaengeAusWert($('code-input').value); }

  async function beitritt(ev) {
    const laenge = codeLaenge();
    // Ein Code von der Karte geht als normales Formular an „Mein Unterricht“.
    if (laenge === 12) return;
    ev.preventDefault();
    if (laenge > 6) {
      $('code-fehler').textContent = 'Der Code ist unvollständig. Auf deiner Karte stehen 12 Zeichen, an der Tafel 6.';
      return;
    }
    const start = ev.currentTarget.querySelector('button');
    if (start.disabled) return;
    start.disabled = true;
    status('Trete bei …');
    $('code-fehler').textContent = $('pseudonym-fehler').textContent = '';
    var code = $('code-input').value.trim().toUpperCase(), pseudonym = $('pseudonym-input').value;
    try {
      var res = await g.fetch('/api/classroom/beitreten', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ code: code, pseudonym: gruppe ? '' : pseudonym,
                               rueckkehrcode: vergeben ? $('rueckkehrcode').value : '',
                               teilnehmercode: gruppe ? $('teilnehmercode').value : '' })
      });
      var data = await res.json().catch(function () { return {}; });
      if (!res.ok) {
        if (data.vergeben) {
          vergeben = true;
          zugangsart();
          $('pseudonym-fehler').textContent = data.detail;
          $('rueckkehrcode').focus();
          status('');
          return;
        }
        if (data.gruppe || res.status === 400) {
          gruppe = Boolean(data.gruppe);
          zugangsart();
        }
        const feld = data.gruppe || res.status === 400 ? 'pseudonym' : 'code';
        // Ist der Auftrag nicht mehr gültig, muss das erste Feld wieder erreichbar sein.
        if (res.status === 404) { gruppe = false; zugangsart(); }
        $(feld + '-fehler').textContent = data.gruppe
          // Ohne Eingabe genügt der Hinweis unter dem Feld.
          ? ($('teilnehmercode').value ? 'Dieser Code passt nicht zu diesem Auftrag. Prüfe deine Karte oder frag deine Lehrkraft.' : '')
          : (data.detail || 'Beitritt fehlgeschlagen.').replace('Pseudonym', 'Kürzel');
        (data.gruppe ? $('teilnehmercode') : $(feld + '-input')).focus();
        status('');
        return;
      }
      $('teilnehmercode').value = '';
      tokenSpeichern(data.token);
      zeigeAuftrag(data);
    } catch (e) {
      $('code-fehler').textContent = 'Keine Verbindung. Prüfe das WLAN und versuche es noch einmal.';
      status('');
    } finally { start.disabled = false; }
  }

  let vergeben = false; // Das Kürzel gibt es schon: Jetzt wird der Rückkehrcode gebraucht.
  let gruppe = false; // Der Auftrag gehört zu einer Lerngruppe: Jetzt wird der Code von der Karte gebraucht.
  function zugangsart() {
    const selbst = codeLaenge() > 6;
    if (selbst) gruppe = false;
    $('code-input').type = selbst ? 'password' : 'text';
    $('kuerzel-label').hidden = $('pseudonym-input').hidden = $('pseudonym-input').disabled = selbst || gruppe;
    $('teilnehmer-label').hidden = $('teilnehmercode').hidden = $('teilnehmercode').disabled = !gruppe;
    $('teilnehmer-hinweis').hidden = $('anderer-code').hidden = !gruppe;
    // Immer nur ein Feld „Dein Code“ zeigen.
    $('code-label').hidden = $('code-input').hidden = $('code-hinweis').hidden = gruppe;
    if (selbst || gruppe) vergeben = false;
    $('rueckkehr-label').hidden = $('rueckkehrcode').hidden = $('rueckkehrcode').disabled = !vergeben;
    if (!vergeben) $('rueckkehrcode').value = '';
    $('teilnehmercode').required = gruppe;
    if (!gruppe) $('teilnehmercode').value = '';
    $('starten').textContent = selbst ? 'Mein Unterricht öffnen →' : 'Anfangen →';
  }

  function init() {
    $('code-input').addEventListener('input', () => {
      gruppe = false;
      $('code-fehler').textContent = '';
      zugangsart();
    });
    $('pseudonym-input').addEventListener('input', () => {
      vergeben = false;
      $('pseudonym-fehler').textContent = '';
      zugangsart();
    });
    zugangsart();
    $('beitritt-form').addEventListener('submit', beitritt);
    $('anderer-code').addEventListener('click', () => {
      gruppe = false;
      $('code-input').value = $('code-fehler').textContent = $('pseudonym-fehler').textContent = '';
      zugangsart();
      $('code-input').focus();
    });
    $('vergessen').addEventListener('click', function () {
      if (sitzung.offen.length && !g.confirm('Deine Ergebnisse sind noch nicht übertragen. Wirklich verwerfen und den Auftrag verlassen?')) return;
      tokenSpeichern('');
      zeigeBeitritt();
      $('code-input').focus();
    });
    $('erneut').addEventListener('click', synchronisieren);
    g.addEventListener('online', synchronisieren);
    tokenLaden();
    g.addEventListener('hashchange', () => {
      if (location.hash.startsWith('#code=')) einstieg();
    });
    einstieg();
  }

  function einstieg() {
    const start = new URLSearchParams(location.hash.slice(1));
    const code = start.get('code');
    if (code) {
      history.replaceState(null, '', location.pathname);
      if (sitzung.offen.length && !g.confirm('Auftrag wechseln und ungesendete Ergebnisse verwerfen?')) return synchronisieren();
      tokenSpeichern('');
      zeigeBeitritt();
      $('code-input').value = code;
      gruppe = start.get('gruppe') === '1';
      zugangsart();
      (gruppe ? $('teilnehmercode') : codeLaenge() === 12 ? $('starten') : $('pseudonym-input')).focus();
    } else if (sitzung.token) synchronisieren();
    else zeigeBeitritt();
  }

  if (g.document.readyState === 'loading') g.document.addEventListener('DOMContentLoaded', init);
  else init();
})();
