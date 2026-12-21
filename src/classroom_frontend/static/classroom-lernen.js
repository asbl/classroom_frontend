(() => {
  const get = id => document.getElementById(id);
  const form = get('zugang'), dialog = get('uebung'), timeline = get('timeline');
  const portal = get('hero');
  const base = portal ? '/lernen' : location.pathname + '/lernen';
  const remembered = 'om-code-gemerkt';
  const input = form.elements.code;
  const format = value => value.toUpperCase().replace(/[ -]/g, '').replace(/^(.{4})(.+)$/, '$1-$2');
  let code, exercises, localKey, active, frame;

  async function request(path, options = {}) {
    const response = await fetch(base + path, { ...options, redirect: 'error', cache: 'no-store',
      headers: { 'X-Code': code, ...options.headers } });
    if (!response.ok) throw new Error('Zugang oder Material nicht verfügbar.');
    return response;
  }

  function show(token, result) {
    if (!result || !Number.isInteger(result.total)) return;
    timeline.querySelector('[data-result="' + token + '"]').textContent =
      '✓ ' + result.correct + '/' + result.total + ' ' + '★'.repeat(Math.max(0, Math.min(3, result.stars || 0)));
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

  form.onsubmit = async event => {
    event.preventDefault();
    form.querySelector('button').disabled = true;
    code = format(input.value.trim());
    try {
      const data = await (await request('')).json();
      exercises = data.exercises;
      let done = {};
      if (!data.individual) {
        const bytes = new TextEncoder().encode(JSON.stringify([location.origin + '/api/events', code]));
        const hash = new Uint8Array(await crypto.subtle.digest('SHA-256', bytes));
        localKey = 'om:v2:' + Array.from(hash, n => n.toString(16).padStart(2, '0')).join('') + ':done';
        try { done = JSON.parse(localStorage.getItem(localKey)) || {}; } catch {}
      }
      timeline.innerHTML = data.html;
      loadImages();
      for (const [token, item] of Object.entries(exercises)) show(token, item.result || done[item.key]);
      get('meldung').textContent = '';
      get('speicher').textContent = data.individual ? 'Lernstand im Einzelcode' : 'Lernstand nur auf diesem Gerät';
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
    } catch {
      code = null;
      get('meldung').textContent = 'Zugang fehlgeschlagen. Prüfe deinen Code und die Klasse.';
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
  dialog.onclose = () => { frame?.remove(); frame = active = null; };

  timeline.onclick = async event => {
    const button = event.target.closest('button');
    if (!button || !code) return;
    const { pdf, app, query } = button.dataset;
    if (pdf) {
      try {
        const file = await (await request('/pdf/' + pdf, { method: 'POST' })).blob();
        const link = document.createElement('a');
        link.href = URL.createObjectURL(file);
        link.download = button.textContent.replace(/ · PDF$/, '') + '.pdf';
        link.click();
        setTimeout(() => URL.revokeObjectURL(link.href), 60000);
      } catch { get('meldung').textContent = 'PDF nicht verfügbar. Bitte lade die Seite neu.'; }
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
      const launch = document.createElement('form'), input = document.createElement('input');
      launch.method = 'post';
      launch.target = frame.name;
      launch.action = base + '/app/' + app + '?' + query;
      input.type = 'hidden';
      input.name = 'code';
      input.value = code;
      launch.append(input);
      document.body.append(launch);
      launch.submit();
      launch.remove();
    }
  };

  window.addEventListener('message', async event => {
    if (!frame || event.source !== frame.contentWindow || event.origin !== 'null' ||
        event.data?.type !== 'classroom-round') return;
    const token = active, { correct, total, stars } = event.data;
    try {
      let result = await (await request('/stand/' + token, { method: 'POST',
        headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ correct, total, stars }) })).json();
      if (localKey) {
        const done = JSON.parse(localStorage.getItem(localKey)) || {};
        const key = exercises[token].key;
        if (done[key]?.stars > result.stars) result = done[key];
        done[key] = result;
        localStorage.setItem(localKey, JSON.stringify(done));
      }
      show(token, result);
      if (active === token) get('ergebnis').textContent = 'Lernstand gespeichert';
    } catch {
      get(active === token ? 'ergebnis' : 'meldung').textContent = 'Lernstand konnte nicht gespeichert werden.';
    }
  });
})();
