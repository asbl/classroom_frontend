(() => {
  function leichtQuery(query, enabled) {
    if (enabled) return query;
    const params = new URLSearchParams(query);
    params.delete('beispiel');
    if (params.get('profil') === 'F') params.set('profil', 'S');
    return params.toString();
  }

  function findStored(stored, meta) {
    for (const key of [meta.key, ...(meta.aliases || [])]) {
      if (Object.prototype.hasOwnProperty.call(stored, key)) {
        return {key, value: stored[key] || {}, erst: stored[key + '|erst'] || null};
      }
    }
    return {key: meta.key, value: {}, erst: null};
  }

  function firstEstimate(stored, key, value) {
    const result = {...stored}, previous = stored[key];
    result[key] = value;
    if (previous && Object.keys(previous).length && !result[key + '|erst'] &&
        JSON.stringify(previous) !== JSON.stringify(value)) result[key + '|erst'] = previous;
    return result;
  }

  function httpError(status) {
    const error = new Error('HTTP ' + status);
    error.status = status;
    return error;
  }

  function accessErrorMessage(error) {
    const status = error?.status;
    if (status === 401 || status === 403) return 'Überprüfe deinen Code.';
    if (status === 404) return 'Dieses Material ist gerade nicht verfügbar.';
    if (Number.isInteger(status)) return 'Material ist gerade vorübergehend nicht verfügbar.';
    return 'Keine Verbindung. Versuche es erneut.';
  }

  function saveErrorMessage(error, subject = 'Dein Ergebnis') {
    if (error?.status === 401 || error?.status === 403) {
      return 'Deine Anmeldung ist abgelaufen. Melde dich erneut an.';
    }
    const prefix = Number.isInteger(error?.status) ? '' : 'Keine Verbindung. ';
    return prefix + subject + ' konnte nicht gespeichert werden. Erneut versuchen.';
  }

  const api = {leichtQuery, findStored, firstEstimate, httpError, accessErrorMessage, saveErrorMessage};
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (typeof document === 'undefined') return;

  const ANTWORTEN = [['hilfreich', 'Passt'], ['zu-schwer', 'Zu schwer'],
    ['unklar', 'Erklärung unklar'], ['technik', 'Technik kaputt']];

  /** Kurze Frage nach der Übungsrunde: Ein Tipp sendet sofort, der Kommentar kommt freiwillig danach. */
  function roundQuestion(previous, send) {
    const form = document.createElement('form'), fields = document.createElement('fieldset');
    const legend = document.createElement('legend'), note = document.createElement('span');
    const text = document.createElement('input'), submit = document.createElement('button');
    let chosen = null;
    legend.textContent = 'Wie war diese Übung?';
    note.setAttribute('role', 'status');
    text.maxLength = 280;
    text.placeholder = 'Was genau? (freiwillig, keine Namen)';
    text.setAttribute('aria-label', 'Freiwilliger Kommentar');
    submit.textContent = 'Kommentar senden';
    text.hidden = submit.hidden = true;
    fields.append(legend);
    for (const [value, label] of ANTWORTEN) {
      const button = document.createElement('button');
      button.type = 'button';
      button.textContent = label;
      button.setAttribute('aria-pressed', String(previous === value));
      button.onclick = async () => {
        const answer = value === 'hilfreich' ? {wert: value} : {wert: 'nicht-hilfreich', grund: value};
        if (!await send(answer, form)) return;
        chosen = answer;
        fields.querySelectorAll('[aria-pressed]').forEach(other => {
          other.setAttribute('aria-pressed', String(other === button));
        });
        text.hidden = submit.hidden = value === 'hilfreich';
      };
      fields.append(button);
    }
    form.onsubmit = async event => {
      event.preventDefault();
      if (!chosen || !text.value.trim() || !await send({...chosen, text: text.value}, form)) return;
      text.value = '';
      text.hidden = submit.hidden = true;
    };
    fields.append(text, submit, note);
    form.append(fields);
    return form;
  }

  const get = id => document.getElementById(id);
  const form = get('zugang'), dialog = get('uebung'), timeline = get('timeline');
  const portal = get('hero');
  const base = portal ? '/lernen' : location.pathname + '/lernen';
  const remembered = 'om-code-gemerkt';
  const input = form.elements.code;
  const format = value => value.toUpperCase().replace(/[ -]/g, '').replace(/^(.{4})(.+)$/, '$1-$2');
  let code, exercises = {}, diagnoses = {}, tests = {}, feedbackKeys = {}, loadedDiagnose = {};
  let feedbackDrafts = {}, localBase = null, individual = false, active, frame;
  let light = true;
  try { light = localStorage.getItem('om-leicht') !== '0'; } catch {}

  async function request(path, options = {}) {
    const response = await fetch(base + path, {...options, redirect: 'error', cache: 'no-store',
      headers: {'X-Code': code, ...options.headers}});
    if (!response.ok) throw httpError(response.status);
    return response;
  }

  function status(message) { get('meldung').textContent = message; }

  function show(token, result) {
    if (!result || !Number.isInteger(result.total)) return;
    const target = timeline.querySelector('[data-result="' + token + '"]');
    if (target) target.textContent =
      '✓ ' + result.correct + '/' + result.total + ' ' + '★'.repeat(Math.max(0, Math.min(3, result.stars || 0)));
  }

  async function storageBase() {
    if (!crypto?.subtle) return null;
    const bytes = new TextEncoder().encode(JSON.stringify([location.origin + '/api/events', code]));
    const hash = new Uint8Array(await crypto.subtle.digest('SHA-256', bytes));
    return 'om:v2:' + Array.from(hash, n => n.toString(16).padStart(2, '0')).join('') + ':';
  }

  function readObject(key) {
    if (!localBase) return {};
    try {
      const value = JSON.parse(localStorage.getItem(localBase + key) || '{}');
      return value && typeof value === 'object' && !Array.isArray(value) ? value : {};
    } catch { return {}; }
  }

  function writeObject(key, value) {
    if (!localBase) throw new Error('Kein Gerätespeicher verfügbar.');
    localStorage.setItem(localBase + key, JSON.stringify(value));
  }

  function deviceId() {
    if (!localBase) return null;
    try {
      const key = localBase + 'geraet';
      let id = localStorage.getItem(key);
      if (id && /^[a-z0-9]{8,32}$/.test(id)) return id;
      id = '';
      for (let i = 0; i < 16; i++) id += 'abcdefghijklmnopqrstuvwxyz0123456789'.charAt(Math.floor(Math.random() * 36));
      localStorage.setItem(key, id);
      return id;
    } catch { return null; }
  }

  function loadImages() {
    const images = new Map();
    const observer = new IntersectionObserver(rows => {
      for (const {target, isIntersecting} of rows) {
        if (!isIntersecting) continue;
        observer.unobserve(target);
        const token = target.dataset.bild;
        if (!images.has(token)) {
          images.set(token, request('/bild/' + token, {method: 'POST'})
            .then(response => response.blob()).then(blob => URL.createObjectURL(blob)));
        }
        images.get(token).then(url => { target.src = url; }).catch(() => target.remove());
      }
    });
    timeline.querySelectorAll('[data-bild]').forEach(image => observer.observe(image));
  }

  function applyLight() {
    const box = get('leicht');
    if (box) box.checked = light;
    timeline.querySelectorAll('[data-app]').forEach(button => {
      if (button.dataset.originalQuery === undefined) button.dataset.originalQuery = button.dataset.query || '';
      button.dataset.query = leichtQuery(button.dataset.originalQuery, light);
    });
  }

  function updateDiagnoseCounter(card) {
    const total = card.querySelectorAll('.diag-zeile').length;
    const answered = card.querySelectorAll('.wahl[aria-pressed="true"]').length;
    card.querySelector('.diag-ergebnis').textContent =
      answered + ' von ' + total + ' eingeschätzt · ' + (total - answered) + ' offen';
  }

  function initializeDiagnoses() {
    loadedDiagnose = {};
    const stored = readObject('diagnose');
    for (const [token, meta] of Object.entries(diagnoses)) {
      const card = timeline.querySelector('[data-diagnose-form="' + token + '"]');
      if (!card) continue;
      const current = individual ? {value: meta.value || {}, erst: meta.erst || null} : findStored(stored, meta);
      meta.value = current.value;
      meta.erst = current.erst;
      loadedDiagnose[token] = JSON.stringify(current.value);
      card.querySelectorAll('[data-diag]').forEach(button => {
        button.setAttribute('aria-pressed', String(current.value[button.dataset.nr] === button.dataset.wert));
      });
      updateDiagnoseCounter(card);
      const total = card.querySelectorAll('.diag-zeile').length;
      card.querySelector('.diag-eingabe').open = Object.keys(current.value).length < total;
    }
  }

  /* Neuestes Testergebnis je Nummer: beim Einzelcode vom Server, sonst nur auf diesem Gerät. */
  function showTests() {
    for (const [token, meta] of Object.entries(diagnoses)) {
      const card = timeline.querySelector('[data-diagnose-form="' + token + '"]');
      for (const target of card?.querySelectorAll('[data-geprueft]') || []) {
        const result = (tests[meta.key] || {})[target.dataset.geprueft];
        const passed = !!result?.bestanden;
        target.textContent = result ? 'Test: ' + result.ok0 + ' von ' + result.n + ' richtig' : '';
        target.classList.toggle('bestanden', passed);
        target.classList.toggle('offen', !!result && !passed);
      }
    }
  }

  function startTest(button) {
    const {test: token, testNr, bogen, query} = button.dataset;
    const listed = new URLSearchParams(query || '').get('kompetenzen');
    const selected = testNr ? [testNr] : listed ? listed.split(',') : null;
    const send = async body => (await request('/test/' + token, {method: 'POST',
      headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)})).json();
    const box = get('test');
    get('test-inhalt').replaceChildren();
    box.showModal();
    ClassroomTest.starte({
      ziel: get('test-inhalt'), kompetenzen: selected, senden: send,
      extra: individual ? {} : {geraet: deviceId()},
      fehlertext: error => saveErrorMessage(error, 'Dein Test'),
      gewertet(result) {
        // Auch der Gesamttest zählt für die gleich nummerierten Zeilen seines Bogens.
        const form = bogen || button.closest('.zeile-inhalt')?.querySelector(
          '[data-test="' + token + '"][data-bogen]')?.dataset.bogen;
        const key = diagnoses[form]?.key;
        if (!key) return;
        tests[key] = {...tests[key]};
        for (const item of result.kompetenzen) tests[key][item.id] = {ok0: item.richtig, n: item.gesamt, bestanden: item.bestanden};
        if (!individual) try { writeObject('tests', tests); } catch {}
        showTests();
      },
      fertig() { box.close(); }
    });
  }

  function initializeFeedback() {
    const stored = readObject('feedback');
    for (const [token, key] of Object.entries(feedbackKeys)) {
      const button = timeline.querySelector('[data-fb-auf="' + token + '"]');
      if (!button) continue;
      const value = stored[key], panel = button.parentNode.querySelector('.fb-panel');
      button.textContent = value ? 'Bewertung ändern' : 'Wie war’s?';
      panel.querySelectorAll('[data-fb-wert-zu]').forEach(choice => {
        choice.setAttribute('aria-pressed', String(choice.dataset.wert === value));
      });
      let thanks = panel.querySelector('.fb-danke');
      if (value && !thanks) {
        thanks = document.createElement('span');
        thanks.className = 'fb-danke';
        thanks.textContent = 'Danke!';
        panel.append(thanks);
      } else if (!value && thanks) thanks.remove();
    }
  }

  async function initialize(data) {
    exercises = data.exercises || {};
    diagnoses = data.diagnoses || {};
    feedbackKeys = data.feedback || {};
    feedbackDrafts = {};
    individual = data.individual;
    localBase = await storageBase();
    tests = individual
      ? Object.fromEntries(Object.values(diagnoses).map(meta => [meta.key, meta.geprueft || {}]))
      : readObject('tests');
    const done = individual ? {} : readObject('done');
    timeline.innerHTML = data.html;
    loadImages();
    for (const [token, item] of Object.entries(exercises)) show(token, item.result || done[item.key]);
    applyLight();
    // Beispielaufgaben sind auf schmalen Geräten eingeklappt.
    const wide = matchMedia('(min-width: 40rem)').matches;
    timeline.querySelectorAll('.diag-beispiel').forEach(example => { example.open = wide; });
    initializeDiagnoses();
    showTests();
    initializeFeedback();
    const improved = get('verbessert');
    improved.replaceChildren();
    improved.hidden = !data.verbessert?.length;
    if (!improved.hidden) {
      const title = document.createElement('h2'), list = document.createElement('ul');
      title.textContent = 'Dank eurer Rückmeldungen verbessert';
      for (const text of data.verbessert) list.append(Object.assign(document.createElement('li'), {textContent: text}));
      improved.append(title, list);
    }
    status('');
    get('speicher').textContent = individual ? 'Lernstand im Einzelcode' : 'Lernstand nur auf diesem Gerät';
    if (portal) {
      try {
        sessionStorage.setItem('om-code', code);
        if (get('code-merken').checked) localStorage.setItem(remembered, code);
        else localStorage.removeItem(remembered);
      } catch {}
      document.querySelector('.top .status').textContent = data.name;
      portal.hidden = true;
    }
    form.reset();
    form.hidden = true;
    get('lernen').hidden = false;
    get('abmelden').hidden = false;
  }

  form.onsubmit = async event => {
    event.preventDefault();
    form.querySelector('button').disabled = true;
    code = format(input.value.trim());
    try {
      const data = await (await request('')).json();
      await initialize(data);
    } catch (error) {
      code = null;
      localBase = null;
      status(accessErrorMessage(error));
    } finally { form.querySelector('button').disabled = false; }
  };
  get('abmelden').onclick = () => {
    if (portal) {
      try { sessionStorage.removeItem('om-code'); localStorage.removeItem(remembered); } catch {}
    }
    location.reload();
  };
  if (portal) {
    input.oninput = () => { input.value = format(input.value); };
    const codes = new URLSearchParams(location.hash.slice(1)).getAll('code');
    let initial = '';
    if (codes.length) {
      history.replaceState(null, '', location.pathname + location.search);
      if (codes.length === 1) initial = codes[0];
    } else {
      try {
        const saved = localStorage.getItem(remembered);
        initial = sessionStorage.getItem('om-code') || saved || '';
        get('code-merken').checked = !!saved && saved === initial;
      } catch {}
    }
    if (/^[0-9A-HJKMNP-TV-Z]{4}-[0-9A-HJKMNP-TV-Z]{4}$/i.test(initial)) {
      input.value = initial;
      form.requestSubmit();
    }
  }
  get('zurueck').onclick = () => dialog.close();
  get('test-zurueck').onclick = () => get('test').close();
  get('test').onclose = () => get('test-inhalt').replaceChildren();
  dialog.onclose = () => { frame?.remove(); frame = active = null; askAfterRound(null); };

  function askAfterRound(token) {
    const box = get('rundenfrage');
    box.replaceChildren();
    box.hidden = !token;
    if (!token) return;
    const key = 'runde|' + exercises[token].key;
    box.append(roundQuestion(readObject('feedback')[key], async (answer, form) => {
      const send = form.querySelectorAll('button');
      send.forEach(button => { button.disabled = true; });
      try {
        await request('/feedback/' + token, {method: 'POST', headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({...answer, geraet: individual ? null : deviceId()})});
        try {
          const stored = readObject('feedback');
          stored[key] = answer.grund || answer.wert;
          writeObject('feedback', stored);
        } catch {}
        if (active === token) form.querySelector('[role=status]').textContent = 'Danke, das hilft uns!';
        return true;
      } catch {
        form.querySelector('[role=status]').textContent = 'Nicht gesendet. Bitte noch einmal antippen.';
        return false;
      } finally { send.forEach(button => { button.disabled = false; }); }
    }));
  }

  async function sendFeedback(button) {
    const token = button.dataset.fbSenden, panel = button.closest('.fb-panel');
    const value = feedbackDrafts[token] || readObject('feedback')[feedbackKeys[token]];
    if (!value) {
      status('Bitte zuerst „Hilfreich“ oder „Nicht hilfreich“ wählen.');
      return;
    }
    button.disabled = true;
    try {
      await request('/feedback/' + token, {method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({wert: value, text: panel.querySelector('.fb-text').value,
          geraet: individual ? null : deviceId()})});
      try {
        const stored = readObject('feedback');
        stored[feedbackKeys[token]] = value;
        writeObject('feedback', stored);
      } catch {}
      delete feedbackDrafts[token];
      panel.querySelector('.fb-text').value = '';
      initializeFeedback();
      status('Danke für deine Bewertung!');
    } catch {
      status('Deine Bewertung wurde nicht gesendet. Bitte noch einmal versuchen.');
    } finally { button.disabled = false; }
  }

  async function saveDiagnose(button) {
    const token = button.dataset.diagSpeichern, meta = diagnoses[token];
    const card = button.closest('.diagnose'), values = {};
    card.querySelectorAll('.wahl[aria-pressed="true"]').forEach(choice => {
      values[choice.dataset.nr] = choice.dataset.wert;
    });
    const stored = readObject('diagnose'), current = findStored(stored, meta);
    const previous = individual ? (meta.value || {}) : current.value;
    if (!individual && JSON.stringify(previous) !== loadedDiagnose[token]) {
      status('Der Bogen wurde inzwischen geändert. Bitte lade die Seite neu.');
      return;
    }
    button.disabled = true;
    try {
      let warning = '';
      if (individual) {
        const result = await (await request('/diagnose/' + token, {method: 'POST',
          headers: {'Content-Type': 'application/json'}, body: JSON.stringify({werte: values, vorher: previous})})).json();
        meta.value = result.value;
        meta.erst = result.erst;
      } else {
        const migrated = {...stored};
        if (!Object.prototype.hasOwnProperty.call(migrated, meta.key) && current.key !== meta.key) {
          migrated[meta.key] = stored[current.key];
          if (stored[current.key + '|erst']) migrated[meta.key + '|erst'] = stored[current.key + '|erst'];
        }
        const updated = firstEstimate(migrated, meta.key, values);
        writeObject('diagnose', updated);
        meta.value = values;
        meta.erst = updated[meta.key + '|erst'] || null;
        try {
          await request('/diagnose/' + token, {method: 'POST', headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({werte: values, geraet: deviceId()})});
        } catch { warning = ' Auf diesem Gerät gespeichert; die Meldung an die Lehrkraft fehlgeschlagen.'; }
      }
      loadedDiagnose[token] = JSON.stringify(values);
      status('Einschätzung gespeichert.' + warning);
    } catch (error) {
      status(saveErrorMessage(error, 'Deine Einschätzung'));
    } finally { button.disabled = false; }
  }

  timeline.onclick = async event => {
    const button = event.target.closest('button');
    if (!button || !code) return;
    const {pdf, app, query, fbAuf, fbWertZu, fbSenden, diag, diagSpeichern} = button.dataset;
    if (fbAuf) {
      const panel = button.parentNode.querySelector('.fb-panel'), open = panel.hidden;
      panel.hidden = !open;
      button.setAttribute('aria-expanded', String(open));
    } else if (fbWertZu) {
      feedbackDrafts[fbWertZu] = button.dataset.wert;
      button.parentNode.querySelectorAll('.fb-wert').forEach(choice => {
        choice.setAttribute('aria-pressed', String(choice.dataset.wert === feedbackDrafts[fbWertZu]));
      });
    } else if (fbSenden) {
      await sendFeedback(button);
    } else if (button.dataset.test) {
      startTest(button);
    } else if (diag) {
      const card = button.closest('.diagnose'), pressed = button.getAttribute('aria-pressed') === 'true';
      card.querySelectorAll('[data-diag="' + diag + '"][data-nr="' + button.dataset.nr + '"]').forEach(choice => {
        choice.setAttribute('aria-pressed', 'false');
      });
      if (!pressed) button.setAttribute('aria-pressed', 'true');
      updateDiagnoseCounter(card);
    } else if (diagSpeichern) {
      await saveDiagnose(button);
    } else if (button.dataset.seite) {
      // Das Fenster sofort beim Klick öffnen, sonst blockiert der Browser es nach dem Abruf.
      const page = window.open('', '_blank');
      if (page) page.opener = null;
      try {
        const {url} = await (await request('/seite/' + button.dataset.seite, {method: 'POST'})).json();
        if (page) page.location.replace(url); else location.assign(url);
      } catch {
        page?.close();
        status('Seite nicht verfügbar. Bitte lade die Seite neu.');
      }
    } else if (pdf) {
      try {
        const file = await (await request('/pdf/' + pdf, {method: 'POST'})).blob();
        const link = document.createElement('a');
        link.href = URL.createObjectURL(file);
        link.download = (button.textContent.replace(/ · PDF$/, '').replace(/^Lösung$/, 'Lösung') || 'Material') + '.pdf';
        link.click();
        setTimeout(() => URL.revokeObjectURL(link.href), 60000);
      } catch { status('PDF nicht verfügbar. Bitte lade die Seite neu.'); }
    } else if (app) {
      active = app;
      frame = document.createElement('iframe');
      frame.setAttribute('sandbox', 'allow-scripts');
      frame.title = button.textContent;
      frame.name = 'aufgabe';
      dialog.append(frame);
      get('ergebnis').textContent = '';
      dialog.showModal();
      // POST ins isolierte Fenster. Der Code erscheint weder in der URL noch im App-Dokument.
      const launch = document.createElement('form'), hidden = document.createElement('input');
      launch.method = 'post';
      launch.target = frame.name;
      launch.action = base + '/app/' + app + '?' + query;
      hidden.type = 'hidden';
      hidden.name = 'code';
      hidden.value = code;
      launch.append(hidden);
      document.body.append(launch);
      launch.submit();
      launch.remove();
    }
  };

  timeline.addEventListener('change', event => {
    if (event.target.id !== 'leicht') return;
    light = event.target.checked;
    try { localStorage.setItem('om-leicht', light ? '1' : '0'); } catch {}
    applyLight();
  });

  window.addEventListener('message', async event => {
    if (!frame || event.source !== frame.contentWindow || event.origin !== 'null' ||
        event.data?.type !== 'classroom-round') return;
    const token = active, {correct, total, stars, withHelp, durationMs, errors} = event.data;
    const eventId = globalThis.crypto?.randomUUID?.() ||
      `round-${Date.now()}-${Math.random().toString(36).slice(2)}`;
    try {
      let result = await (await request('/stand/' + token, {method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({correct, total, stars, withHelp, durationMs, eventId, errors})})).json();
      if (!individual && localBase) {
        const done = readObject('done'), key = exercises[token].key;
        if (done[key]?.stars > result.stars) result = done[key];
        done[key] = result;
        writeObject('done', done);
      }
      show(token, result);
      if (active === token) {
        get('ergebnis').textContent = 'Gespeichert.';
        askAfterRound(token);
      }
    } catch (error) {
      get(active === token ? 'ergebnis' : 'meldung').textContent = saveErrorMessage(error);
    }
  });
})();
