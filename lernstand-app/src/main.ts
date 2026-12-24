import './style.css';
import { DEFAULT_LETTER_TEXTS, LETTER_FIELDS, type LetterTextKey, validateMoodleUrl, resultColor } from './letter-content';
import { AREAS, LIMITS, availableFor, classify, createPlans, label, uniqueNames, validatePlan, type Area, type Catalog, type Material, type Mode, type Plan, type Student } from './domain';

const app = document.querySelector<HTMLDivElement>('#app')!;
const escape = (s: string | number) => String(s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]!));
let worker: Worker;
let requestId = 0, generation = 0;
const pending = new Map<number, { resolve: (value: any) => void; reject: (reason: Error) => void; timer: ReturnType<typeof setTimeout>; arm: () => void }>();
let students: Student[] = [], materials: Material[] = [], plans: Plan[] = [], issues: string[] = [];
let mode: Mode = 'all', target = 12, counts = Object.fromEntries(AREAS.map(a => [a.id, 1])) as Record<Area, number>;
let busy = '', message = '', error = false, fileName = '', materialSource = 'Materialbestand wird geladen', editor: string | undefined;
let materialUpdatedAt: string | null = null;
const materialDate = (value: string | null) => value && Number.isFinite(Date.parse(value)) ? new Intl.DateTimeFormat('de-DE', { timeZone: 'Europe/Berlin' }).format(new Date(value)) : 'unbekannt';
let moodleUrl = '', moodleQr = false, materialQr = false, printedMaterial = false;
let letterTexts = { ...DEFAULT_LETTER_TEXTS };
let exportContent: 'both' | 'letters' | 'materials' = 'both';
let materialFiles: object[] = [], workerMaterialsReady = false;
let solutionFree = false, progress = 0, downloadUrl: string | undefined, letterDownloadUrl: string | undefined, previewUrl: string | undefined;
let fetchController = new AbortController();
let rendering = false, renderQueued = false;
function startWorker() {
  workerMaterialsReady = false;
  worker = new Worker(new URL('./worker.ts', import.meta.url), { type: 'module' });
  worker.onmessage = ({ data }) => {
    const request = pending.get(data.id);
    if (!request) return;
    if (data.progress) { request.arm(); progress = Math.round(data.progress.done / data.progress.total * 100); const bar = document.querySelector('progress'); if (bar) bar.value = progress; const label = document.querySelector('#progress-label'); if (label) label.textContent = `${data.progress.done} von ${data.progress.total} PDFs erstellt`; return; }
    clearTimeout(request.timer); pending.delete(data.id);
    if (data.error) request.reject(new Error(data.error)); else request.resolve(data.result);
  };
  worker.onerror = () => restartWorker('Die Verarbeitung wurde beendet. Deine Klassendaten bleiben erhalten. Bitte erneut versuchen.');
}
function stopWorker(reason: string) {
  worker?.terminate();
  for (const p of pending.values()) { clearTimeout(p.timer); p.reject(new Error(reason)); }
  pending.clear();
}
function restartWorker(reason: string) { stopWorker(reason); startWorker(); }
function rpc<T>(type: string, data: object = {}): Promise<T> {
  return new Promise((resolve, reject) => {
    const id = ++requestId;
    const request = { resolve, reject, timer: undefined as unknown as ReturnType<typeof setTimeout>, arm: () => {
      clearTimeout(request.timer);
      request.timer = setTimeout(() => restartWorker('Die Verarbeitung hat seit zwei Minuten keinen Fortschritt gemeldet. Deine Klassendaten und Einstellungen bleiben erhalten. Bitte erneut versuchen.'), 120_000);
    } };
    request.arm();
    pending.set(id, request);
    worker.postMessage({ id, type, ...data });
  });
}
function clearPreview() { if (previewUrl) URL.revokeObjectURL(previewUrl); previewUrl = undefined; document.querySelector('#preview-download')?.remove(); }
function clearDownload() { clearPreview(); if (downloadUrl) URL.revokeObjectURL(downloadUrl); if (letterDownloadUrl) URL.revokeObjectURL(letterDownloadUrl); downloadUrl = letterDownloadUrl = undefined; }
async function run(label: string, work: () => Promise<void>) {
  const current = generation;
  busy = label; message = ''; error = false; render();
  try { await work(); }
  catch (e) { if (current === generation) { message = e instanceof Error ? e.message : 'Die Verarbeitung ist fehlgeschlagen.'; error = true; } }
  finally { if (current === generation) { busy = ''; render(); } }
}
function summary(plan: Plan) { const selected = materials.filter(m => plan.selected.includes(m.id)); return { count: selected.length, pages: selected.reduce((sum, m) => sum + m.pages, 0) }; }
function hasErrors() { return !plans.length || plans.some(p => validatePlan(p, materials)); }
function isExporting() { return busy === 'Beispielbrief wird erstellt …' || busy === 'Förderpakete werden erstellt …' || busy === 'Briefe werden erstellt …'; }
function render() {
  if (rendering) {
    if (!renderQueued) { renderQueued = true; queueMicrotask(() => { renderQueued = false; render(); }); }
    return;
  }
  rendering = true;
  try {
  const names = uniqueNames(students);
  const totalPages = plans.reduce((sum, p) => sum + summary(p).pages, 0);
  const active = plans.find(p => p.student.id === editor);
  const options: [Mode, string, string][] = [ ['all', 'Alles Passende', 'Alle PDFs aus der jeweiligen Stufe.'], ['count', 'Gleiche Anzahl', 'Gleich viele PDFs pro Bereich.'], ['pages', 'Gleiches Seitenziel', 'Möglichst gleicher Gesamtumfang.'], ['individual', 'Individuell auswählen', 'Material je Schüler anpassen.'] ];
  app.innerHTML = `<div class="shell">
    <header class="topbar"><div class="brand"><span class="brand-mark" aria-hidden="true">↗</span>Lernstand</div><span class="privacy">● Schülerdaten bleiben auf diesem Gerät</span></header>
    <div class="hero"><div class="eyebrow">Lernstand 5 · Mathematik</div><h1>Für jeden Lernstand<br>das passende Material.</h1><p>Excel-Vorlage auswählen, Förderpakete zusammenstellen und als ZIP herunterladen. Individuell für deine Klasse.</p></div>
    <ol class="steps"><li class="${!students.length ? 'active' : ''}"><span>1</span>Vorlage auswählen</li><li class="${students.length && !(downloadUrl || letterDownloadUrl) ? 'active' : ''}"><span>2</span>Material abstimmen</li><li class="${downloadUrl || letterDownloadUrl ? 'active' : ''}"><span>3</span>Pakete herunterladen</li></ol>
    <div class="status ${error ? 'error' : ''}" role="${error ? 'alert' : 'status'}">${escape(message)}</div>
    ${busy ? `<div class="status"><div class="busy"><strong>${escape(busy)}</strong><button id="cancel">${isExporting() ? 'Abbrechen' : 'Abbrechen & zurücksetzen'}</button></div>${isExporting() ? `<progress max="100" value="${progress}" aria-label="Exportfortschritt"></progress><span id="progress-label" role="status" aria-live="polite">0 von ${busy === 'Beispielbrief wird erstellt …' ? 1 : plans.length} PDFs erstellt</span>` : ''}</div>` : ''}
    <main class="grid">
      <section class="card"><div class="section-head"><h2>Deine Klassendaten</h2>${students.length ? `<span class="badge">${students.length} Schüler</span>` : '<span class="badge">Schritt 1</span>'}</div><p class="muted">Die ausgefüllte Lernstand-Vorlage im Format .xlsx.</p>
        <div class="drop" id="drop"><div class="drop-icon" aria-hidden="true">▤</div><strong>${fileName ? escape(fileName) : 'Excel-Datei hier hineinziehen'}</strong><p class="muted">${students.length ? 'Datei erkannt. Die Materialauswahl findest du unten.' : 'Punkte aus allen fünf Kompetenzbereichen, Namen sind freiwillig.'}</p><label class="file-button">${students.length ? 'Andere Datei auswählen' : 'Datei auswählen'}<input id="xlsx" type="file" accept=".xlsx" aria-label="Excel-Datei auswählen"></label></div>
        <div class="template"><span class="muted">Noch keine ausgefüllte Datei?</span><button id="template">↓ Leere Vorlage herunterladen</button></div><p class="info-line">Punkte: je 0–4 im schriftlichen Rechnen, je 0–14 für Operations- und Zahlverständnis. Leere Felder gelten nicht als null.</p>
      </section>
      <aside class="aside"><section class="card"><h2 class="aside-title">Hinweise</h2><ul class="note-list"><li><strong>Eine PDF pro Schüler</strong>Persönlicher Brief mit farbiger Auswertung und ausgewählten Arbeitsblättern.</li><li><strong>Ein ZIP für die ganze Klasse</strong>Herunterladen, entpacken und ausdrucken.</li></ul></section>
      <section class="card"><div class="section-head"><h2 class="aside-title">Materialbestand</h2><span class="badge ${issues.length ? 'warn' : ''}">${materials.length} PDFs</span></div><p class="small">${escape(materialSource)}</p><p class="small" id="material-date">Stand des Materials: ${escape(materialDate(materialUpdatedAt))}</p>
      ${issues.length ? `<details><summary>${issues.length} Hinweise zum Bestand</summary><ul class="issues">${issues.map(i => `<li>${escape(i)}</li>`).join('')}</ul></details>` : '<p class="small">Alle Stufen sind mit Material hinterlegt.</p>'}
      <p><a id="download-all-materials" href="./foerdermaterial-komplett.zip" download="foerdermaterial-komplett.zip">↓ Komplettes Material als ZIP herunterladen</a></p><p class="small">Alle bereitgestellten Arbeitsblätter und Lösungen, nach Fachbereich und Stufe sortiert. Ohne Excel-Datei oder Upload.</p>
      <details class="folder-controls"><summary>Eigenen Materialordner verwenden</summary><p class="small">Wähle den Ordner mit den fünf Fachbereichen. Darunter liegen die exakt benannten Stufen, z. B. „Stufe 1a“ oder „Stufe1“. Die PDFs bleiben lokal.</p><label class="checkline"><input id="solutions" type="checkbox" ${solutionFree ? 'checked' : ''}>Die PDFs enthalten nur Aufgaben, keine Musterlösungen.</label><label class="file-button folder-button">Materialordner auswählen<input id="folder" type="file" webkitdirectory multiple aria-label="Materialordner auswählen" ${!solutionFree ? 'disabled' : ''}></label></details></section></aside>
      <section class="card full letter-settings"><h2>Brief für Eltern und Schüler</h2><p><a id="example-letter" href="./beispielbrief.pdf" target="_blank" rel="noopener">Beispielbrief (PDF) ansehen ↗</a></p><p class="small">Der Beispielbrief enthält erfundene Daten. Bearbeite unten die Texte und prüfe deine Änderungen mit „Vorschau mit meinen Texten“. Dafür ist keine Excel-Datei nötig.</p><p>Für alle eingelesenen Schüler werden persönliche Briefe mit Erklärung, farbiger Auswertung und Übungshinweisen erstellt. Du kannst die Briefe einzeln oder zusammen mit Fördermaterial als ZIP herunterladen.</p><details id="letter-editor"><summary>Elternbrief anpassen</summary><p class="small">Die Texte werden in alle Briefe übernommen. {name} wird durch den jeweiligen Namen ersetzt. Namen sind freiwillig; ohne Namen entfällt die persönliche Anrede. Ergebnisse und passende Übungsempfehlungen werden automatisch ergänzt. Änderungen gelten für diese Sitzung.</p>${LETTER_FIELDS.map(field => `<label for="letter-${field.key}">${field.label}</label><textarea id="letter-${field.key}" data-letter-text="${field.key}" maxlength="5000" rows="${field.key === 'title' ? 2 : 4}">${escape(letterTexts[field.key])}</textarea>`).join('')}<button id="reset-letter">Standardtexte wiederherstellen</button></details><label class="checkline"><input id="printed-material" type="checkbox" ${printedMaterial ? 'checked' : ''}>Übungsmaterial wurde schriftlich ausgeteilt</label><p class="small">Ergänzt den Hinweis auf passendes Material in Papierform und seine Erstellung mit Hilfe von KI.</p><label class="checkline"><input id="material-qr" type="checkbox" ${materialQr ? 'checked' : ''}>QR-Code zu den kostenlosen Bausteinen ergänzen (für den Ausdruck)</label><label for="moodle-url">Moodle-Kurs-URL (optional)</label><input id="moodle-url" type="url" maxlength="500" placeholder="https://moodle.schule.de/course/view.php?id=…" value="${escape(moodleUrl)}"><p class="small">Ohne URL entfällt der Moodle-Abschnitt im Brief. Der Briefdownload funktioniert auch bei fehlenden Arbeitsblättern.</p><label class="checkline"><input id="moodle-qr" type="checkbox" ${moodleQr ? 'checked' : ''}>Moodle-QR-Code für den Ausdruck ergänzen (mit URL)</label><button id="preview-letter">Vorschau mit meinen Texten (PDF) ↓</button>${previewUrl ? `<p><a id="preview-download" href="${previewUrl}" target="_blank" rel="noopener">Angepassten Beispielbrief öffnen ↗</a></p>` : ''}${students.length ? `<button id="letters" class="letter-download">Briefe für ${students.length} Schüler herunterladen ↓</button>${letterDownloadUrl ? `<p><a id="download-letters" href="${letterDownloadUrl}" download="lernstand-briefe.zip">Briefe erneut herunterladen</a></p>` : ''}` : ''}</section>
      ${students.length ? `<section class="card full"><div class="section-head"><div><h2>Förderpakete abstimmen</h2><p class="muted">Passende Stufe, passender Umfang. Jeder Bereich bleibt vertreten.</p></div><span class="badge">Schritt 2</span></div><label for="export-content">Inhalt des ZIP</label><select id="export-content"><option value="both" ${exportContent === 'both' ? 'selected' : ''}>Elternbriefe und Fördermaterial</option><option value="letters" ${exportContent === 'letters' ? 'selected' : ''}>Nur Elternbriefe</option><option value="materials" ${exportContent === 'materials' ? 'selected' : ''}>Nur Fördermaterial</option></select><div ${exportContent === 'letters' ? 'hidden' : ''}><div class="modes">${options.map(([value, title, description]) => `<label class="mode"><input type="radio" name="mode" value="${value}" ${mode === value ? 'checked' : ''}><span><strong>${title}</strong><small>${description}</small></span></label>`).join('')}</div>
      ${mode === 'count' ? `<div class="options">${AREAS.map(a => { const max = Math.min(...students.map(s => availableFor(s, materials).filter(m => m.area === a.id).length)); return `<label>${a.label}<select data-count="${a.id}" aria-label="PDF-Anzahl ${a.label}" ${max < 1 ? 'disabled' : ''}>${max < 1 ? '<option>Material fehlt</option>' : Array.from({ length: max }, (_, i) => `<option value="${i + 1}" ${counts[a.id] === i + 1 ? 'selected' : ''}>${i + 1} PDF${i ? 's' : ''}</option>`).join('')}</select></label>`; }).join('')}</div><p class="info-line">Eine vollständige Quell-PDF zählt als ein Arbeitsblatt. Seitenzahl und Bearbeitungszeit können unterschiedlich sein.</p>` : ''}
      ${mode === 'pages' ? `<div class="options"><label>Aufgabenseiten pro Schüler<input id="target" type="number" min="1" max="300" step="1" value="${target}"></label></div><p class="info-line">Nur vollständige PDFs, mindestens eine pro Bereich. Abweichungen vom Ziel werden ausgewiesen.</p>` : ''}
      ${mode === 'individual' ? '<p class="info-line">Über „Anpassen“ wählst du die Arbeitsblätter für jeden Schüler aus.</p>' : ''}
      <div class="table-wrap"><table><thead><tr><th>Schüler / Datei</th>${AREAS.map(a => `<th>${a.label}</th>`).join('')}<th>Umfang</th><th>Auswahl</th></tr></thead><tbody>${plans.map((p, i) => { const s = summary(p), problem = validatePlan(p, materials); return `<tr><td class="student-name"><strong>${escape(label(p.student))}</strong><input class="name-input" data-name="${escape(p.student.id)}" value="${escape(p.student.name)}" maxlength="120" placeholder="Name (optional)" aria-label="Name für ${escape(p.student.kuerzel || `Zeile ${p.student.id.replace(/^row-/, '')}`)}" autocomplete="off"><small>${escape(names[i])}</small></td>${AREAS.map(a => `<td><span class="level result-${resultColor(a.id, p.student.scores[a.id])}">${escape(p.student.levels[a.id])}</span><small>${p.student.scores[a.id]} / ${a.max} Punkte</small></td>`).join('')}<td><strong>${s.pages} Seiten</strong><small>${s.count} PDFs${exportContent === 'both' ? ' + persönlicher Brief' : ''}</small>${mode === 'pages' && s.pages !== target ? `<div class="badge warn">${s.pages - target > 0 ? '+' : ''}${s.pages - target} zum Ziel</div>` : ''}${problem ? `<div class="row-error">${escape(problem)}</div>` : ''}</td><td><button class="edit" data-edit="${p.student.id}" aria-label="Material für ${escape(label(p.student))} anpassen">Anpassen</button></td></tr>`; }).join('')}</tbody></table></div>
      ${active ? `<div class="editor"><div class="section-head"><strong>Material für ${escape(label(active.student))}</strong><button id="close-editor">Schließen</button></div><p class="small">Änderungen wechseln zu „Individuell auswählen“. Jede PDF wird vollständig übernommen.</p>${AREAS.map(a => `<fieldset><legend>${a.label} · ${escape(active.student.levels[a.id])}</legend>${availableFor(active.student, materials).filter(m => m.area === a.id).map(m => `<label><input type="checkbox" data-material="${escape(m.id)}" ${active.selected.includes(m.id) ? 'checked' : ''}>${escape(m.name)} <span class="small">${m.pages} Seiten</span></label>`).join('') || '<span class="row-error">Noch kein Material vorhanden.</span>'}</fieldset>`).join('')}</div>` : ''}
      </div><div class="export-bar"><p>${plans.length} Schüler · ${exportContent === 'letters' ? 'persönliche Elternbriefe' : `${totalPages} Aufgabenseiten insgesamt`}${exportContent !== 'letters' && hasErrors() ? '<br><span class="row-error">Bitte fehlendes Material oder unvollständige Auswahlen ergänzen.</span>' : ''}</p><button class="primary" id="export" ${exportContent !== 'letters' && hasErrors() ? 'disabled' : ''}>ZIP mit ${plans.length} PDFs erstellen ↓</button></div>${downloadUrl ? `<p><a id="download" href="${downloadUrl}" download="foerdermaterial.zip">ZIP erneut herunterladen</a></p>` : ''}</section>` : ''}
    </main><footer class="footer"><span>Keine Konten. Keine Speicherung deiner Klassendaten durch die App.</span><button id="reset" class="quiet">Alles zurücksetzen</button></footer></div>`;
  bind();
  if (busy) app.querySelectorAll<HTMLInputElement | HTMLButtonElement | HTMLSelectElement>('input, button, select, textarea').forEach(el => { if (!['reset', 'cancel'].includes(el.id)) el.disabled = true; });
  } finally { rendering = false; }
}
function bind() {
  document.querySelectorAll<HTMLInputElement>('[data-name]').forEach(el => el.addEventListener('change', () => {
    const name = el.value.trim();
    for (const student of [...students, ...plans.map(p => p.student)]) if (student.id === el.dataset.name) student.name = name;
    clearDownload(); document.querySelector('#download')?.remove(); document.querySelector('#download-letters')?.remove();
    const cell = el.closest('td')!;
    const student = students.find(s => s.id === el.dataset.name)!;
    cell.querySelector('strong')!.textContent = label(student);
    cell.querySelector('small')!.textContent = uniqueNames(students)[students.indexOf(student)];
  }));
  document.querySelector('#preview-letter')?.addEventListener('click', () => previewLetter());
  document.querySelector('#printed-material')?.addEventListener('change', e => { printedMaterial = (e.target as HTMLInputElement).checked; clearDownload(); render(); });
  document.querySelector('#export-content')?.addEventListener('change', e => { exportContent = (e.target as HTMLSelectElement).value as typeof exportContent; clearDownload(); render(); });
  document.querySelectorAll<HTMLTextAreaElement>('[data-letter-text]').forEach(el => el.addEventListener('input', () => { letterTexts[el.dataset.letterText as LetterTextKey] = el.value; clearDownload(); document.querySelector('#download')?.remove(); document.querySelector('#download-letters')?.remove(); }));
  document.querySelector('#reset-letter')?.addEventListener('click', () => { letterTexts = { ...DEFAULT_LETTER_TEXTS }; clearDownload(); render(); (document.querySelector('#letter-editor') as HTMLDetailsElement).open = true; });
  document.querySelector('#moodle-url')?.addEventListener('input', e => { moodleUrl = (e.target as HTMLInputElement).value; clearDownload(); document.querySelector('#download')?.remove(); document.querySelector('#download-letters')?.remove(); });
  document.querySelector('#moodle-qr')?.addEventListener('change', e => { moodleQr = (e.target as HTMLInputElement).checked; clearDownload(); render(); });
  document.querySelector('#material-qr')?.addEventListener('change', e => { materialQr = (e.target as HTMLInputElement).checked; clearDownload(); render(); });
  document.querySelector('#letters')?.addEventListener('click', () => downloadExport('letters'));
  document.querySelector('#reset')?.addEventListener('click', () => reset());
  document.querySelector('#cancel')?.addEventListener('click', () => { if (isExporting()) restartWorker('Export abgebrochen. Deine Klassendaten und Einstellungen bleiben erhalten.'); else reset('Vorgang abgebrochen. Die Klassendaten wurden zurückgesetzt.'); });
  document.querySelector('#xlsx')?.addEventListener('change', e => { const file = (e.target as HTMLInputElement).files?.[0]; if (file) importFile(file); });
  const drop = document.querySelector('#drop')!;
  drop.addEventListener('dragover', e => { e.preventDefault(); if (!busy) drop.classList.add('drag'); });
  drop.addEventListener('dragleave', () => drop.classList.remove('drag'));
  drop.addEventListener('drop', e => { e.preventDefault(); drop.classList.remove('drag'); if (!busy) { const file = (e as DragEvent).dataTransfer?.files[0]; if (file) importFile(file); } });
  document.querySelector('#template')?.addEventListener('click', () => run('Vorlage wird erstellt …', async () => { const bytes = await rpc<ArrayBuffer>('template'); const url = URL.createObjectURL(new Blob([bytes], { type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet' })); save(url, 'Lernstand-Vorlage.xlsx'); setTimeout(() => URL.revokeObjectURL(url), 1000); }));
  document.querySelector('#solutions')?.addEventListener('change', e => { solutionFree = (e.target as HTMLInputElement).checked; (document.querySelector('#folder') as HTMLInputElement).disabled = !solutionFree; });
  document.querySelector('#folder')?.addEventListener('change', e => { const files = [...((e.target as HTMLInputElement).files ?? [])]; if (files.length) loadFolder(files); });
  document.querySelectorAll<HTMLInputElement>('input[name=mode]').forEach(el => el.addEventListener('change', () => { mode = el.value as Mode; if (mode !== 'individual') recalculate(); else { clearDownload(); render(); } }));
  document.querySelectorAll<HTMLSelectElement>('[data-count]').forEach(el => el.addEventListener('change', () => { counts[el.dataset.count as Area] = Number(el.value); recalculate(); }));
  document.querySelector('#target')?.addEventListener('change', e => { const value = Number((e.target as HTMLInputElement).value); if (Number.isInteger(value) && value >= 1 && value <= 300) { if (value === target) return; target = value; recalculate(); } else { message = 'Bitte ein ganzzahliges Seitenziel zwischen 1 und 300 eingeben.'; error = true; render(); } });
  document.querySelectorAll<HTMLButtonElement>('[data-edit]').forEach(el => el.addEventListener('click', () => { editor = el.dataset.edit; render(); document.querySelector('.editor')?.scrollIntoView({ behavior: 'smooth', block: 'nearest' }); }));
  document.querySelector('#close-editor')?.addEventListener('click', () => { editor = undefined; render(); });
  document.querySelectorAll<HTMLInputElement>('[data-material]').forEach(el => el.addEventListener('change', () => { const plan = plans.find(p => p.student.id === editor)!; mode = 'individual'; clearDownload(); plan.selected = el.checked ? [...plan.selected, el.dataset.material!] : plan.selected.filter(id => id !== el.dataset.material); render(); }));
  document.querySelector('#export')?.addEventListener('click', () => downloadExport(exportContent === 'letters' ? 'letters' : 'export'));
}
async function previewLetter() {
  progress = 0;
  await run('Beispielbrief wird erstellt …', async () => {
    const bytes = await rpc<Uint8Array>('preview', { letterTexts, moodleUrl: validateMoodleUrl(moodleUrl), moodleQr, materialQr, printedMaterial });
    clearPreview();
    previewUrl = URL.createObjectURL(new Blob([new Uint8Array(bytes)], { type: 'application/pdf' }));
    save(previewUrl, 'beispielbrief-angepasst.pdf');
    message = 'Beispielbrief mit deinen aktuellen Texten und erfundenen Schülerdaten erstellt.';
  });
}
async function downloadExport(kind: 'letters' | 'export') {
  progress = 0;
  await run(kind === 'letters' ? 'Briefe werden erstellt …' : 'Förderpakete werden erstellt …', async () => {
    const includeLetter = kind === 'letters' || exportContent === 'both';
    const url = includeLetter ? validateMoodleUrl(moodleUrl) : '';
    if (kind === 'export' && !workerMaterialsReady) {
      await rpc<Catalog>('materials', { files: materialFiles });
      workerMaterialsReady = true;
    }
    const bytes = await rpc<Uint8Array>(kind, { plans, materials, moodleUrl: url, moodleQr, materialQr, printedMaterial, letterTexts, includeLetter });
    const previous = kind === 'letters' ? letterDownloadUrl : downloadUrl;
    if (previous) URL.revokeObjectURL(previous);
    const download = URL.createObjectURL(new Blob([new Uint8Array(bytes)], { type: 'application/zip' }));
    if (kind === 'letters') letterDownloadUrl = download; else downloadUrl = download;
    save(download, kind === 'letters' ? 'lernstand-briefe.zip' : 'foerdermaterial.zip');
    message = kind === 'letters' ? `${students.length} persönliche Briefe mit Auswertung erstellt. Du kannst sie auch erneut herunterladen.` : 'Fertig. Das ZIP enthält für jeden Schüler eine PDF. Du kannst es auch erneut herunterladen.';
  });
}
function save(url: string, name: string) { const a = document.createElement('a'); a.href = url; a.download = name; document.body.append(a); a.click(); a.remove(); }
async function importFile(file: File) {
  if (busy) return;
  clearDownload(); students = []; plans = []; fileName = ''; editor = undefined;
  await run('Excel-Datei wird geprüft …', async () => {
    if (!/\.xlsx$/i.test(file.name)) throw new Error('Bitte eine .xlsx-Datei auswählen.');
    if (file.size > LIMITS.inputBytes) throw new Error('Die Excel-Datei darf höchstens 5 MB groß sein.');
    students = await rpc<Student[]>('import', { file }); fileName = file.name; mode = 'all';
    plans = createPlans(students, materials, mode, counts, target);
    message = `${students.length} Schüler erkannt. Persönliche Briefe sind bereit zur Erstellung. Bitte Materialumfang und Auswahl prüfen.`;
  });
}
async function loadGroup() {
  const group = new URLSearchParams(location.search).get('gruppe');
  if (!group || !/^[1-9][0-9]{0,17}$/.test(group)) return;
  await run('Ergebnisse der Lerngruppe werden geladen …', async () => {
    const response = await fetch(`../gruppen/${group}/erhebungen/daten.json`, { cache: 'no-store', redirect: 'error', signal: fetchController.signal });
    if (!response.ok) throw new Error('Die Lerngruppe konnte nicht geladen werden.');
    const data = await response.json() as { gruppe: string; personen: { id: number; kuerzel: string; punkte: number[] }[] };
    if (!data.personen.length) throw new Error('Für diese Lerngruppe sind noch keine Ergebnisse eingetragen.');
    students = data.personen.slice(0, LIMITS.students).map(person => ({
      id: `member-${person.id}`, name: '', kuerzel: person.kuerzel,
      scores: Object.fromEntries(AREAS.map((a, i) => [a.id, person.punkte[i]])) as Student['scores'],
      levels: Object.fromEntries(AREAS.map((a, i) => [a.id, classify(a.id, person.punkte[i])])) as Student['levels'],
    }));
    fileName = `Lerngruppe ${data.gruppe}`; mode = 'all'; editor = undefined;
    plans = createPlans(students, materials, mode, counts, target);
    message = `${students.length} Ergebnisse aus der Lerngruppe übernommen. Namen kannst du freiwillig ergänzen; sie bleiben auf diesem Gerät.`;
  });
}
function normalizeCounts() { for (const a of AREAS) { const max = Math.min(...students.map(s => availableFor(s, materials).filter(m => m.area === a.id).length)); counts[a.id] = Math.max(1, Math.min(counts[a.id], max)); } }
async function recalculate() { clearDownload(); normalizeCounts(); await run('Materialauswahl wird berechnet …', async () => { plans = await rpc<Plan[]>('plans', { students, materials, mode, counts, target }); }); }
async function loadFolder(files: File[]) {
  if (busy || !solutionFree) return;
  await run('Materialordner wird geprüft …', async () => {
    const pdfs = files.filter(f => /\.pdf$/i.test(f.name));
    if (!pdfs.length) throw new Error('Der gewählte Ordner enthält keine PDFs.');
    if (pdfs.length > LIMITS.materialCount || pdfs.reduce((sum, f) => sum + f.size, 0) > LIMITS.materialBytes) throw new Error('Höchstens 150 PDFs und insgesamt 80 MB Material möglich.');
    const entries = pdfs.map((file, i) => ({ id: `local-${i}`, file, path: file.webkitRelativePath.split('/').slice(1).join('/') }));
    const result = await rpc<Catalog>('materials', { files: entries });
    materialFiles = entries; workerMaterialsReady = true;
    materials = result.materials; issues = result.issues; materialSource = `Lokaler Ordner: ${files[0].webkitRelativePath.split('/')[0]}`;
    const usedIds = new Set(materials.map(m => m.id));
    const latest = Math.max(0, ...entries.filter(e => usedIds.has(e.id)).map(e => e.file.lastModified));
    materialUpdatedAt = latest ? new Date(latest).toISOString() : null;
    clearDownload(); mode = 'all'; editor = undefined; plans = createPlans(students, materials, mode, counts, target);
    message = `${materials.length} Material-PDFs lokal eingelesen. ${issues.length ? 'Bitte die Hinweise zum Bestand prüfen.' : 'Alle Stufen sind vorhanden.'}`;
  });
}
async function loadStatic() {
  const current = generation;
  await run('Materialbestand wird geladen …', async () => {
    const response = await fetch('./catalog.json', { cache: 'no-cache', signal: fetchController.signal });
    if (!response.ok) throw new Error('Der Materialkatalog konnte nicht geladen werden. Du kannst einen lokalen Materialordner auswählen.');
    const catalog = await response.json() as Catalog;
    if (catalog.materials.length > LIMITS.materialCount) throw new Error('Der Materialkatalog ist zu groß.');
    let total = 0;
    const files = [];
    for (const material of catalog.materials) {
      const url = new URL(material.url!, location.href);
      if (url.origin !== location.origin) throw new Error('Materialien müssen vom gleichen Server stammen.');
      const result = await fetch(url, { signal: fetchController.signal });
      if (!result.ok) throw new Error('Eine Materialdatei konnte nicht geladen werden.');
      const reader = result.body!.getReader(), chunks: Uint8Array[] = [];
      let length = 0;
      while (true) {
        const { value, done } = await reader.read(); if (done) break;
        total += value.length; length += value.length;
        if (total > LIMITS.materialBytes) { await reader.cancel(); throw new Error('Der Materialbestand überschreitet 80 MB.'); }
        chunks.push(value);
      }
      const bytes = new Uint8Array(length); let offset = 0; for (const chunk of chunks) { bytes.set(chunk, offset); offset += chunk.length; }
      files.push({ id: material.id, material, bytes: bytes.buffer });
    }
    if (current !== generation) return;
    const loaded = await rpc<Catalog>('materials', { files });
    materialFiles = files; workerMaterialsReady = true;
    materials = loaded.materials; issues = [...new Set([...catalog.issues, ...loaded.issues])];
    materialUpdatedAt = catalog.materialUpdatedAt ?? null;
    materialSource = materials.length ? 'Bereitgestellte, lösungsfreie Materialien' : 'Noch keine fertigen Materialien bereitgestellt';
  });
}
function reset(note = 'Alle Klassendaten und erzeugten Dateien wurden aus der App entfernt.') {
  generation++; fetchController.abort(); fetchController = new AbortController(); stopWorker('Zurückgesetzt.'); clearDownload();
  materialUpdatedAt = null; materialSource = 'Materialbestand wird geladen';
  students = []; plans = []; materials = []; issues = []; fileName = ''; editor = undefined; mode = 'all'; target = 12; counts = Object.fromEntries(AREAS.map(a => [a.id, 1])) as Record<Area, number>; solutionFree = false; letterTexts = { ...DEFAULT_LETTER_TEXTS }; exportContent = 'both'; moodleUrl = ''; moodleQr = false; materialQr = false; printedMaterial = false; materialFiles = []; progress = 0; message = note; error = false; busy = '';
  const current = generation;
  startWorker(); render(); loadStatic().then(() => { if (current === generation && !error) { message = note; render(); } });
}
window.addEventListener('pagehide', () => { fetchController.abort(); stopWorker('Seite geschlossen.'); clearDownload(); });
window.addEventListener('pageshow', event => { if (event.persisted) reset(); });
startWorker(); render(); void loadStatic().then(() => { if (!error) return loadGroup(); });
