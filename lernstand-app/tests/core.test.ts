import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { existsSync } from 'node:fs';
import * as XLSX from 'xlsx';
import { PDFDocument } from 'pdf-lib';
import { unzipSync, zipSync } from 'fflate';
import { AREAS, classify, closestPages, createPlans, parseMaterialPath, uniqueNames, validatePlan, sortMaterials, missingMaterials, materialFolder, isSolutionPath, availableFor, label, type Material, type Student, type Area } from '../src/domain';
import { makeTemplate, parseWorkbook, checkWorkbookZip } from '../src/import';
import { exportZip } from '../src/export';
function student(name = 'Max M.', n = 0): Student { return { id: name, name, scores: Object.fromEntries(AREAS.map(a => [a.id, n])) as Record<Area, number>, levels: Object.fromEntries(AREAS.map(a => [a.id, classify(a.id, n)])) as Record<Area, string> }; }
const counts = Object.fromEntries(AREAS.map(a => [a.id, 1])) as Record<Area, number>;
function materials(): Material[] { return AREAS.flatMap(a => a.levels.flatMap(level => [1, 2, 3].map(n => ({ id: `${a.id}/${level}/${n}`, area: a.id, level, name: `${n}.pdf`, pages: n })))); }
function workbook(edit: (ws: XLSX.WorkSheet) => void): ArrayBuffer { const wb = XLSX.read(makeTemplate()); edit(wb.Sheets['schriftliches Rechnen']); return XLSX.write(wb, { type: 'array', bookType: 'xlsx' }); }
function fill(ws: XLSX.WorkSheet, row = 3, name = 'Max M.', score = 0) { ws[`A${row}`] = { t: 's', v: name }; for (const a of AREAS) ws[`${a.column}${row}`] = { t: 'n', v: score }; }

test('Einstufungen an allen Grenzen', () => {
  for (const a of AREAS.slice(0, 3)) { assert.equal(classify(a.id, 2), 'Lücken'); assert.equal(classify(a.id, 3), 'ok'); assert.equal(classify(a.id, 4), 'ok'); }
  for (const [score, expected] of [[0,'Stufe 1a'],[3,'Stufe 1a'],[4,'Stufe 1b'],[5,'Stufe 1b'],[6,'Stufe 2'],[7,'Stufe 2'],[10,'Stufe 2'],[11,'Stufe 3'],[12,'Stufe 3'],[14,'Stufe 3']] as const) assert.equal(classify('operationsverstaendnis', score), expected);
  for (const [score, expected] of [[0,'Stufe 1'],[4,'Stufe 1'],[5,'Stufe 2a'],[6,'Stufe 2a'],[7,'Stufe 2a'],[8,'Stufe 2b'],[9,'Stufe 2b'],[10,'Stufe 2b'],[11,'Stufe 3'],[12,'Stufe 3'],[14,'Stufe 3']] as const) assert.equal(classify('zahlenverstaendnis', score), expected);
});
// Die fremde Originalvorlage liegt nicht im Repository; lokal unter temp/ ablegen, um sie zu prüfen.
test('Originalvorlage: keine fiktiven Schüler durch Formeln und Summen', { skip: !existsSync(new URL('../temp/Lernstand21-Vorlage.xlsx', import.meta.url)) }, async () => {
  const bytes = await readFile(new URL('../temp/Lernstand21-Vorlage.xlsx', import.meta.url));
  assert.throws(() => parseWorkbook(bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength)), /Keine ausgefüllten/);
  const wb = XLSX.read(bytes); fill(wb.Sheets['schriftliches Rechnen']);
  const result = parseWorkbook(XLSX.write(wb, { type: 'array', bookType: 'xlsx' }));
  assert.equal(result.length, 1); assert.equal(result[0].scores.division, 0); assert.equal(result[0].levels.division, 'Lücken');
});
test('Vorlagenimport lehnt fehlende, negative, zu große und Formelwerte ab', () => {
  for (const value of [-1, 5, 0.5, '2']) assert.throws(() => parseWorkbook(workbook(ws => { fill(ws); ws.C3 = { t: typeof value === 'number' ? 'n' : 's', v: value }; })), /C3/);
  assert.throws(() => parseWorkbook(workbook(ws => { fill(ws); delete ws.C3; })), /C3: Punktwert fehlt/);
  assert.throws(() => parseWorkbook(workbook(ws => { fill(ws); ws.C3.f = '1+1'; })), /C3/);
  const namenlos = parseWorkbook(workbook(ws => { fill(ws); delete ws.A3; }));
  assert.equal(namenlos[0].name, ''); assert.equal(label(namenlos[0]), 'Zeile 3');
  assert.deepEqual(uniqueNames(namenlos), ['zeile_3.pdf']);
  assert.throws(() => parseWorkbook(workbook(ws => { fill(ws); ws.C2.v = 'anders'; })), /Unbekannte Vorlage/);
  assert.equal(parseWorkbook(workbook(ws => { fill(ws); ws.K3 = { t: 's', v: 'Stufe 3' }; }))[0].levels.operationsverstaendnis, 'Stufe 1a');
});
test('XLSX ZIP-Limit und beschädigte Eingaben', () => {
  assert.throws(() => checkWorkbookZip(new ArrayBuffer(10)), /gültige XLSX/);
  const bytes = makeTemplate(); const view = new DataView(bytes);
  for (let i = 0; i < bytes.byteLength - 46; i++) if (view.getUint32(i, true) === 0x02014b50) { view.setUint32(i + 24, 40 * 1024 * 1024, true); break; }
  assert.throws(() => checkWorkbookZip(bytes), /zu groß/);
  const bomb = zipSync({ 'huge.xml': new Uint8Array(31 * 1024 * 1024) });
  const bombView = new DataView(bomb.buffer);
  for (let i = 0; i < bomb.length - 46; i++) if (bombView.getUint32(i, true) === 0x02014b50) { bombView.setUint32(i + 24, 1, true); break; }
  assert.throws(() => checkWorkbookZip(bomb.buffer), /entpackte XLSX-Datei ist zu groß/);
});
test('Ordnernamen werden exakt geprüft', () => {
  assert.equal(parseMaterialPath('division/Stufe1/01.pdf')?.level, 'Lücken');
  assert.equal(parseMaterialPath('division/Stufe2/01.pdf')?.level, 'ok');
  assert.equal(parseMaterialPath('division/Lücken/01.pdf'), undefined);
  assert.equal(parseMaterialPath('division/ok/01.pdf'), undefined);
  assert.ok(parseMaterialPath('operationsverstaendnis/Stufe 3/01.pdf'));
  assert.equal(parseMaterialPath('division/luecken/01.pdf'), undefined);
  assert.equal(parseMaterialPath('operationsverstaendnis/stufe 1/01.pdf'), undefined);
  assert.equal(parseMaterialPath('division/Stufe2/unterordner/01.pdf'), undefined);
});
test('Sichere, global eindeutige Namen auch bei bereits nummerierten Namen', () => {
  const result = uniqueNames(['Max M.', 'Max M.', 'Max M 2', '../../Änne ß', 'CON', '💚'].map(n => student(n)));
  assert.deepEqual(result, ['max_m.pdf', 'max_m_2.pdf', 'max_m_2_2.pdf', 'aenne_ss.pdf', 'schueler_con.pdf', 'schueler.pdf']);
});
test('Vier Modi behalten alle Bereiche und die jeweilige Stufe', () => {
  const ms = materials(); const students = [student(), student('Lea', 4)];
  for (const mode of ['all', 'count', 'pages', 'individual'] as const) {
    const plans = createPlans(students, ms, mode, counts, 12);
    for (const p of plans) { assert.equal(validatePlan(p, ms), undefined); assert.equal(new Set(p.selected).size, p.selected.length); }
    if (mode === 'count') assert.ok(plans.every(p => p.selected.length === 5));
    if (mode === 'all') assert.ok(plans.every(p => p.selected.length === 15));
    if (mode === 'pages') for (const p of plans) assert.equal(ms.filter(m => p.selected.includes(m.id)).reduce((s, m) => s + m.pages, 0), 12);
  }
  assert.match(createPlans(students, [], 'all', counts, 12)[0].error!, /Material fehlt/);
  const bad = createPlans(students, ms, 'all', counts, 12)[0]; bad.selected = []; assert.match(validatePlan(bad, ms)!, /Mindestens/);
});
test('Seitenziel: unerreichbare Ziele, kleinere Zahl bei Gleichstand, große Mindestpakete', () => {
  const ms = AREAS.map(a => ({ id: a.id, area: a.id, level: a.levels[0], name: '01.pdf', pages: 2 }));
  assert.equal(closestPages(ms, 1).length, 5);
  const optional = { ...ms[0], id: 'extra', name: '02.pdf' }; const ids = closestPages([...ms, optional], 11);
  assert.equal(ids.length, 5);
  assert.equal(closestPages(ms.map(m => ({ ...m, pages: 100 })), 1).length, 5);
});
test('Seitenalgorithmus liefert optimale Näherung gegenüber vollständiger Suche', () => {
  for (let seed = 0; seed < 12; seed++) {
    const ms = AREAS.flatMap((a, i) => [0, 1].map(n => ({ id: `${i}-${n}`, area: a.id, level: a.levels[0], name: `${n}.pdf`, pages: 1 + (seed * 7 + i * 3 + n * 5) % 9 })));
    let sums = [0]; for (const a of AREAS) { const options = ms.filter(m => m.area === a.id); sums = sums.flatMap(sum => [sum + options[0].pages, sum + options[1].pages, sum + options[0].pages + options[1].pages]); }
    for (const target of [1, 12, 29, 50, 100]) {
      const expected = sums.sort((a,b) => Math.abs(a-target)-Math.abs(b-target) || a-b)[0];
      const ids = closestPages(ms, target); const actual = ms.filter(m => ids.includes(m.id)).reduce((sum,m)=>sum+m.pages,0);
      assert.equal(actual, expected);
    }
  }
});
test('ZIP mit 30 PDFs: Namen, Seitenreihenfolge und vollständige Originalseiten', async () => {
  const ms = AREAS.map((a,i) => ({ id: a.id, area: a.id, level: a.levels[0], name: `${i}.pdf`, pages: 2 }));
  const buffers = new Map<string, Uint8Array>();
  for (const [i,m] of ms.entries()) { const pdf = await PDFDocument.create(); pdf.addPage([300+i,400]); pdf.addPage([300+i,500]); buffers.set(m.id, await pdf.save()); }
  const students = Array.from({ length: 30 }, (_,i) => ({ ...student(i < 2 ? 'Max M.' : `Kind ${i}`), id: `row-${i}` }));
  const plans = createPlans(students, ms, 'all', counts, 12);
  let done = 0;
  const zip = await exportZip(plans, ms, buffers, n => { done = n; });
  const files = unzipSync(zip); assert.equal(Object.keys(files).length, 30); assert.equal(done, 30);
  assert.ok(files['max_m.pdf']); assert.ok(files['max_m_2.pdf']);
  for (const data of Object.values(files)) { const doc = await PDFDocument.load(data); assert.equal(doc.getPageCount(), 10); assert.deepEqual(doc.getPages().map(p => p.getWidth()), [300,300,301,301,302,302,303,303,304,304]); }
  await assert.rejects(() => exportZip(plans, ms, new Map(), () => {}), /Material fehlt/);
  const corrupt = new Map(buffers); corrupt.set(ms[0].id, new Uint8Array([1,2,3]));
  await assert.rejects(() => exportZip(plans, ms, corrupt, () => {}), /nicht lesbar/);
});

test('Persönliche Briefe ohne Material und vor den Arbeitsblättern, Unicode und URL-Prüfung', async () => {
  const { validateMoodleUrl, resultColor } = await import('../src/letter');
  assert.throws(() => validateMoodleUrl('javascript:alert(1)'), /Moodle/);
  assert.throws(() => validateMoodleUrl('https://user:pass@example.org'), /Moodle/);
  assert.equal(validateMoodleUrl(''), '');
  assert.equal(resultColor('zahlenverstaendnis', 7), 'blue');
  assert.equal(resultColor('operationsverstaendnis', 5), 'red');
  assert.equal(resultColor('division', 3), 'green');
  const fontBytes = new Uint8Array(await readFile(new URL('../src/fonts/DejaVuSans.ttf', import.meta.url)));
  const pupils = [student('Çağla Łucja Nguyễn'), student('Änne Beispiel')];
  const plans = createPlans(pupils, [], 'all', counts, 12);
  const files = unzipSync(await exportZip(plans, [], new Map(), () => {}, { fontBytes, moodleUrl: 'https://moodle.example.org/course/view.php?id=42' }, true));
  assert.equal(Object.keys(files).length, 2);
  for (const bytes of Object.values(files)) assert.equal((await PDFDocument.load(bytes)).getPageCount(), 2);
  const ms = AREAS.map(a => ({ id: a.id, area: a.id, level: a.levels[0], name: 'test.pdf', pages: 1 }));
  const source = await PDFDocument.create(); source.addPage([300, 400]);
  const buffers = new Map<string, Uint8Array>(ms.map(m => [m.id, new Uint8Array()]));
  for (const m of ms) buffers.set(m.id, await source.save());
  const packages = unzipSync(await exportZip(createPlans([pupils[0]], ms, 'all', counts, 12), ms, buffers, () => {}, { fontBytes }));
  const doc = await PDFDocument.load(Object.values(packages)[0]);
  assert.equal(doc.getPageCount(), 7);
  assert.equal(doc.getPage(2).getWidth(), 300);
});

test('sortMaterials ordnet nach Bereich, dann numerisch nach Name, dann nach ID', () => {
  const ms: Material[] = [
    { id: 'z', area: 'zahlenverstaendnis', level: 'Stufe 1', name: '10.pdf', pages: 1 },
    { id: 'a', area: 'subtraktion', level: 'ok', name: '2.pdf', pages: 1 },
    { id: 'b', area: 'subtraktion', level: 'ok', name: '10.pdf', pages: 1 },
    { id: 'd2', area: 'subtraktion', level: 'ok', name: 'gleich.pdf', pages: 1 },
    { id: 'd1', area: 'subtraktion', level: 'ok', name: 'gleich.pdf', pages: 1 },
  ];
  const sorted = sortMaterials(ms);
  assert.deepEqual(sorted.map(m => m.id), ['a', 'b', 'd1', 'd2', 'z']);
  assert.deepEqual(ms.map(m => m.id), ['z', 'a', 'b', 'd2', 'd1'], 'sortMaterials darf das Original-Array nicht verändern');
});

test('missingMaterials listet fehlende Bereich/Stufe-Kombinationen, vollständiger Bestand liefert keine', () => {
  const missingAll = missingMaterials([]);
  assert.equal(missingAll.length, AREAS.reduce((sum, a) => sum + a.levels.length, 0));
  assert.ok(missingAll.every(m => m.startsWith('Material fehlt: ')));
  const complete = AREAS.flatMap(a => a.levels.map(level => ({ id: `${a.id}/${level}`, area: a.id, level, name: '1.pdf', pages: 1 })));
  assert.deepEqual(missingMaterials(complete), []);
  const partial = complete.filter(m => !(m.area === 'division' && m.level === 'ok'));
  assert.deepEqual(missingMaterials(partial), ['Material fehlt: Division / ok']);
});

test('materialFolder bildet Lücken/ok auf Stufe1/Stufe2 ab, andere Stufen bleiben unverändert', () => {
  assert.equal(materialFolder('Lücken'), 'Stufe1');
  assert.equal(materialFolder('ok'), 'Stufe2');
  for (const level of ['Stufe 1a', 'Stufe 1b', 'Stufe 2', 'Stufe 3', 'Stufe 2a', 'Stufe 2b']) assert.equal(materialFolder(level), level);
});

test('isSolutionPath erkennt Lösungsdateien unabhängig von Schreibweise, Groß-/Kleinschreibung und Unicode-Normalform', () => {
  assert.ok(isSolutionPath('division/Stufe2/01-loesung.pdf'));
  assert.ok(isSolutionPath('division/Stufe2/01-lösung.pdf'));
  assert.ok(isSolutionPath('division/Stufe2/01-LOESUNG.PDF'));
  assert.ok(isSolutionPath('division/Stufe2/01-lösung.pdf'), 'zerlegtes ö (NFD) muss erkannt werden');
  assert.ok(!isSolutionPath('division/Stufe2/01-loesung.pdf.bak'));
  assert.ok(!isSolutionPath('division/Stufe2/01.pdf'));
});

test('availableFor filtert und sortiert Material nach der Einstufung des Schülers', () => {
  const s = student('Max M.', 0);
  const ms: Material[] = [
    { id: 'match-2', area: 'subtraktion', level: 'Lücken', name: '2.pdf', pages: 1 },
    { id: 'match-1', area: 'subtraktion', level: 'Lücken', name: '1.pdf', pages: 1 },
    { id: 'other-level', area: 'subtraktion', level: 'ok', name: '1.pdf', pages: 1 },
    { id: 'other-area', area: 'division', level: 'ok', name: '1.pdf', pages: 1 },
  ];
  assert.deepEqual(availableFor(s, ms).map(m => m.id), ['match-1', 'match-2']);
});

test('closestPages lehnt ungültige Ziele ab und verlangt mindestens ein Material pro Bereich', () => {
  const ms = AREAS.map(a => ({ id: a.id, area: a.id, level: a.levels[0], name: '01.pdf', pages: 1 }));
  for (const target of [0, -1, 1.5, 301, NaN, Infinity]) assert.throws(() => closestPages(ms, target), /Ungültiges Seitenziel/);
  const missingArea = ms.filter(m => m.area !== 'division');
  assert.throws(() => closestPages(missingArea, 5), /Mindestens ein Material pro Bereich/);
});

test('createPlans meldet im Anzahl-Modus zu wenige verfügbare PDFs', () => {
  const ms = materials();
  const invalidCounts = { ...counts, subtraktion: 5 };
  const [plan] = createPlans([student()], ms, 'count', invalidCounts, 12);
  assert.deepEqual(plan.selected, []);
  assert.match(plan.error!, /Nicht genügend PDFs: Subtraktion/);
  const zeroCounts = { ...counts, division: 0 };
  assert.match(createPlans([student()], ms, 'count', zeroCounts, 12)[0].error!, /Nicht genügend PDFs: Division/);
});

test('validatePlan lehnt doppelte und fremde Material-IDs ab', () => {
  const ms = materials();
  const plan = createPlans([student()], ms, 'all', counts, 12)[0];
  assert.match(validatePlan({ ...plan, selected: [...plan.selected, plan.selected[0]] }, ms)!, /Ungültige Materialauswahl/);
  assert.match(validatePlan({ ...plan, selected: [...plan.selected, 'unbekannt'] }, ms)!, /Ungültige Materialauswahl/);
});

test('validateMoodleUrl: Protokoll, Zugangsdaten, Länge und leere Eingabe', async () => {
  const { validateMoodleUrl } = await import('../src/letter');
  assert.equal(validateMoodleUrl(), '');
  assert.equal(validateMoodleUrl('   '), '');
  assert.equal(validateMoodleUrl('https://example.org/kurs'), 'https://example.org/kurs');
  assert.equal(validateMoodleUrl('http://example.org/'), 'http://example.org/');
  assert.throws(() => validateMoodleUrl('ftp://example.org'), /Moodle/);
  assert.throws(() => validateMoodleUrl('example.org/kein-protokoll'), /Moodle/);
  assert.throws(() => validateMoodleUrl('https://user@example.org'), /Moodle/);
  assert.throws(() => validateMoodleUrl('https://example.org/' + 'x'.repeat(500)), /Moodle/);
});

test('resultColor deckt alle Bereiche und Stufengrenzen ab', async () => {
  const { resultColor } = await import('../src/letter');
  assert.equal(resultColor('subtraktion', 2), 'red');
  assert.equal(resultColor('subtraktion', 3), 'green');
  assert.equal(resultColor('multiplikation', 2), 'red');
  assert.equal(resultColor('multiplikation', 4), 'green');
  assert.equal(resultColor('division', 2), 'red');
  assert.equal(resultColor('operationsverstaendnis', 0), 'red');
  assert.equal(resultColor('operationsverstaendnis', 5), 'red');
  assert.equal(resultColor('operationsverstaendnis', 6), 'blue');
  assert.equal(resultColor('operationsverstaendnis', 11), 'green');
  assert.equal(resultColor('zahlenverstaendnis', 4), 'red');
  assert.equal(resultColor('zahlenverstaendnis', 5), 'blue');
  assert.equal(resultColor('zahlenverstaendnis', 11), 'green');
});

test('levelMeaning und levelExample liefern für jede Stufe aller Bereiche einen nichtleeren Text', async () => {
  const { levelMeaning, levelExample } = await import('../src/letter');
  const scoresByArea: Record<Area, number[]> = {
    subtraktion: [0, 3], multiplikation: [0, 3], division: [0, 3],
    operationsverstaendnis: [0, 4, 6, 11], zahlenverstaendnis: [0, 5, 8, 11],
  };
  for (const area of AREAS) for (const score of scoresByArea[area.id]) {
    assert.ok(levelMeaning(area.id, score).length > 0, `${area.id}@${score}`);
    assert.ok(levelExample(area.id, score).length > 0, `${area.id}@${score}`);
  }
});

test('recommendations passt sich an Schwellenwerte pro Bereich an', async () => {
  const { recommendations } = await import('../src/letter');
  const base = student('Kind', 10);
  assert.deepEqual(recommendations({ ...base, scores: { ...base.scores, zahlenverstaendnis: 7, operationsverstaendnis: 5, subtraktion: 2, multiplikation: 4, division: 4 } }), [
    'Zahlverständnis (N1, N2): Stellenwerte darstellen, bündeln, am Zahlenstrahl ordnen und vergleichen.',
    'Operationsverständnis (N3, N4): zu Situationen, Bildern und Handlungen passende Rechnungen finden.',
    'Subtraktion (N7B): schriftliches Verfahren verstehen; bei Unsicherheit zuerst Plus/Minus mit N3, N5 üben.',
  ]);
  const strong = { ...base, scores: { ...base.scores, zahlenverstaendnis: 8, operationsverstaendnis: 6, subtraktion: 3, multiplikation: 3, division: 3 } };
  assert.deepEqual(recommendations(strong), [
    'Zahlverständnis vertiefen (N1, N2): Zahlen zerlegen und Veränderungen begründen.',
    'Operationsverständnis vertiefen (N3, N4): Rechengeschichten erfinden, Rechenschritte begründen.',
  ]);
  const weakMultDiv = { ...strong, scores: { ...strong.scores, division: 1 } };
  assert.ok(recommendations(weakMultDiv).some(item => item.startsWith('Multiplikation/Division')));
});

test('resolveLetterTexts übernimmt Standardwerte, erlaubt Überschreibungen und begrenzt die Länge', async () => {
  const { resolveLetterTexts, DEFAULT_LETTER_TEXTS } = await import('../src/letter-content');
  assert.deepEqual(resolveLetterTexts(), DEFAULT_LETTER_TEXTS);
  const overridden = resolveLetterTexts({ greeting: 'Hallo {name}!' });
  assert.equal(overridden.greeting, 'Hallo {name}!');
  assert.equal(overridden.closing, DEFAULT_LETTER_TEXTS.closing);
  assert.throws(() => resolveLetterTexts({ greeting: 'x'.repeat(5001) }), /höchstens 5000 Zeichen/);
  assert.doesNotThrow(() => resolveLetterTexts({ greeting: 'x'.repeat(5000) }));
  assert.throws(() => resolveLetterTexts({ greeting: 42 as unknown as string }), /höchstens 5000 Zeichen/);
});

function findEocd(data: ArrayBuffer): { view: DataView; eocd: number } {
  const view = new DataView(data);
  for (let i = data.byteLength - 22; i >= Math.max(0, data.byteLength - 65557); i--) if (view.getUint32(i, true) === 0x06054b50) return { view, eocd: i };
  throw new Error('EOCD nicht gefunden');
}
test('checkWorkbookZip lehnt verschlüsselte, zu komplexe und beschädigte Zentralverzeichnisse ab', () => {
  const encrypted = makeTemplate();
  { const { view, eocd } = findEocd(encrypted); const offset = view.getUint32(eocd + 16, true); view.setUint16(offset + 8, view.getUint16(offset + 8, true) | 1, true); }
  assert.throws(() => checkWorkbookZip(encrypted), /verschlüsselt/);

  const tooManyEntries = makeTemplate();
  { const { view, eocd } = findEocd(tooManyEntries); view.setUint16(eocd + 10, 501, true); }
  assert.throws(() => checkWorkbookZip(tooManyEntries), /zu komplex/);

  const zeroEntries = makeTemplate();
  { const { view, eocd } = findEocd(zeroEntries); view.setUint16(eocd + 10, 0, true); }
  assert.throws(() => checkWorkbookZip(zeroEntries), /zu komplex/);

  const corruptHeader = makeTemplate();
  { const { view, eocd } = findEocd(corruptHeader); const offset = view.getUint32(eocd + 16, true); view.setUint32(offset, 0xdeadbeef, true); }
  assert.throws(() => checkWorkbookZip(corruptHeader), /Beschädigte XLSX-Datei/);
});
