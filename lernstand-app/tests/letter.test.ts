import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { PDFDocument, PDFArray, PDFRawStream, decodePDFRawStream } from 'pdf-lib';
import { getDocument, type PDFDocumentProxy } from 'pdfjs-dist/legacy/build/pdf.mjs';
import jsQR from 'jsqr';
import { appendLetter, fillName, type LetterOptions, MODULE_LINKS } from '../src/letter';
import { AREAS, classify, type Area, type Student } from '../src/domain';
const fontBytes = new Uint8Array(await readFile(new URL('../src/fonts/DejaVuSans.ttf', import.meta.url)));
const fallbackFontBytes = new Uint8Array(await readFile(new URL('../src/fonts/NotoSansSC-Regular.ttf', import.meta.url)));
function pupil(name: string): Student {
  const scores = { subtraktion: 2, multiplikation: 4, division: 1, operationsverstaendnis: 7, zahlenverstaendnis: 5 };
  return { id: name, name, scores, levels: Object.fromEntries(AREAS.map(a => [a.id, classify(a.id, scores[a.id])])) as Record<Area, string> };
}
async function document(name: string, options: Partial<LetterOptions> = {}) {
  const pdf = await PDFDocument.create();
  await appendLetter(pdf, pupil(name), { fontBytes, fallbackFontBytes, ...options });
  const bytes = await pdf.save();
  return { pdf: await PDFDocument.load(bytes), reader: await getDocument({ data: bytes, useSystemFonts: false }).promise };
}
async function pageText(reader: PDFDocumentProxy, number: number) {
  const content = await (await reader.getPage(number)).getTextContent();
  return content.items.filter(item => 'str' in item).map(item => item.str).join(' ');
}
async function raster(reader: PDFDocumentProxy, number: number) {
  const page = await reader.getPage(number), viewport = page.getViewport({ scale: 2 });
  const factory = reader.canvasFactory as { create(w: number, h: number): { canvas: HTMLCanvasElement; context: CanvasRenderingContext2D } };
  const { canvas, context } = factory.create(Math.ceil(viewport.width), Math.ceil(viewport.height));
  await page.render({ viewport, canvasContext: context }).promise;
  return { page, viewport, context, pixels: context.getImageData(0, 0, canvas.width, canvas.height) };
}
test('Briefinhalt, Ergebnisfarben und echte Links bleiben in der ausgegebenen PDF erhalten', async () => {
  const url = 'https://moodle.example.org/course/view.php?id=42&section=3';
  const { pdf, reader } = await document('Çağla Łucja Nguyễn', { moodleUrl: url });
  try {
    assert.equal(reader.numPages, 2);
    const first = await pageText(reader, 1), results = await pageText(reader, 2);
    assert.ok(first.includes('keine Schulnoten'));
    assert.ok(first.includes('Mathe sicher können'));
    assert.ok(first.includes('(N1, N2)'));
    assert.ok(first.includes('978-3-06-007511-9'));
    assert.ok(first.includes('Seite 1 von 2'));
    assert.ok(results.includes('Çağla Łucja Nguyễn'));
    for (const expected of ['Subtraktion', '2 / 4 Punkte', 'nur teilweise sicher oder unsicher angewendet.', '4 / 4 Punkte', '7 / 14 Punkte', 'Stufe 2', 'Stufe 2a']) assert.ok(results.includes(expected), expected);
    assert.ok(results.includes('Seite 2 von 2'));
    const links = (await Promise.all(Array.from({ length: reader.numPages }, async (_, i) => (await reader.getPage(i + 1)).getAnnotations()))).flat().map(link => link.url);
    assert.ok(links.includes(url));
    assert.ok(links.includes('https://mathe-sicher-koennen.dzlm.de/material-sek/natuerliche-zahlen'));
    assert.ok(links.includes(MODULE_LINKS.N1));
    assert.ok(links.includes(MODULE_LINKS.N2));
    const contents = pdf.getPage(1).node.Contents()!;
    assert.ok(contents instanceof PDFArray);
    const streams = Array.from({ length: contents.size() }, (_, i) => pdf.context.lookup(contents.get(i)) as PDFRawStream);
    const raw = streams.map(stream => new TextDecoder().decode(decodePDFRawStream(stream).decode())).join('\n');
    for (const color of ['0.9 0.68 0.68 rg', '0.7 0.85 0.92 rg', '0.91 0.94 0.81 rg']) assert.ok(raw.includes(color), color);
  } finally { await reader.destroy(); }
});
test('Chinesische Namen sind wirklich sichtbar; lateinische, kyrillische und arabische Namen bleiben lesbar', async () => {
  const { reader } = await document('王小明 أحمد Петро');
  try {
    const text = await pageText(reader, 1);
    assert.ok(text.includes('王小明'));
    assert.ok(text.includes('Петро'));
    assert.ok(text.includes('أحمد'), text);
    assert.ok(!text.includes('\0'));
    const { page, viewport, context } = await raster(reader, 1);
    const content = await page.getTextContent();
    const item = content.items.find(item => 'str' in item && item.str.includes('王小明'));
    assert.ok(item && 'str' in item);
    const [x, y] = viewport.convertToViewportPoint(item.transform[4], item.transform[5]);
    const region = context.getImageData(Math.floor(x), Math.floor(y - item.height * 2), Math.ceil(item.width * 2), Math.ceil(item.height * 2));
    let ink = 0;
    for (let i = 0; i < region.data.length; i += 4) if (region.data[i] < 100 && region.data[i + 1] < 100 && region.data[i + 2] < 100) ink++;
    assert.ok(ink > 100, `Namenszeichen müssen gerendert sein: ${ink} dunkle Pixel`);
  } finally { await reader.destroy(); }
});
test('Nicht unterstützte Zeichen werden vor einem unvollständigen Brief gemeldet', async () => {
  await assert.rejects(() => document('Name \u{10FFFF}'), /U\+10FFFF/);
});
test('Maximale Namen und URLs: keine abgeschnittenen Texte oder isolierten Überschriften und Grußformeln', async () => {
  const name = 'W'.repeat(120);
  const url = 'https://moodle.example.org/?q=' + 'x'.repeat(470);
  const { reader } = await document(name, { moodleUrl: url, moodleQr: true });
  try {
    for (let number = 1; number <= reader.numPages; number++) {
      const page = await reader.getPage(number), content = await page.getTextContent();
      const text = await pageText(reader, number);
      assert.ok(text.includes(`Seite ${number} von ${reader.numPages}`));
      if (text.includes('Mit freundlichen Grüßen')) {
        assert.ok(text.includes('Deine Mathematiklehrkraft'));
        assert.ok(text.includes('Du musst nicht alles sofort können.'));
      }
      for (const item of content.items) if ('str' in item && item.str.trim()) {
        assert.ok(item.transform[4] >= 47 && item.transform[4] + item.width < 551, item.str);
        assert.ok(item.transform[5] > 20 && item.transform[5] + item.height < 825, item.str);
      }
    }
  } finally { await reader.destroy(); }
});
test('Alle optionalen Zusatzblöcke gleichzeitig sprengen die Seite 1 nicht auf 3 Seiten', async () => {
  const names = ['Alex Beispiel', 'Wilhelmine Alexandra Katharina von und zu Hohenzollern'];
  const url = 'https://moodle.example.org/course/view.php?id=42';
  for (const name of names) {
    const { reader } = await document(name, { printedMaterial: true, moodleUrl: url, moodleQr: true, materialQr: true });
    try {
      assert.equal(reader.numPages, 2, name);
      const first = await pageText(reader, 1);
      assert.ok(first.includes('Seite 1 von 2'), name);
    } finally { await reader.destroy(); }
  }
});
test('Optionaler Moodle-QR-Code lässt sich aus der fertigen PDF zum richtigen Kurs decodieren', async () => {
  const url = 'https://moodle.example.org/course/view.php?id=42';
  const { reader } = await document('Alex Beispiel', { moodleUrl: url, moodleQr: true });
  try {
    const { pixels } = await raster(reader, reader.numPages - 1);
    const decoded = jsQR(pixels.data, pixels.width, pixels.height);
    assert.equal(decoded?.data, url);
  } finally { await reader.destroy(); }
});
test('Optionaler QR-Code zu den kostenlosen Bausteinen lässt sich aus der fertigen PDF decodieren', async () => {
  const { reader } = await document('Alex Beispiel', { materialQr: true });
  try {
    const { pixels } = await raster(reader, 1);
    const decoded = jsQR(pixels.data, pixels.width, pixels.height);
    assert.equal(decoded?.data, 'https://mathe-sicher-koennen.dzlm.de/material-sek/natuerliche-zahlen');
  } finally { await reader.destroy(); }
});

test('Angepasste Texte ersetzen Standards, personalisieren Namen und umbrechen lange Absätze', async () => {
  const { reader } = await document('Alex Beispiel', { texts: { greeting: 'Guten Tag {name},', introduction: 'Eigener Einführungstext. '.repeat(180), closing: 'Viele Grüße\nFrau Muster' } });
  try {
    const texts = [];
    for (let n = 1; n <= reader.numPages; n++) {
      texts.push(await pageText(reader, n));
      const content = await (await reader.getPage(n)).getTextContent();
      for (const item of content.items) if ('str' in item && item.str.trim()) assert.ok(item.transform[5] >= 35, item.str);
    }
    const text = texts.join(' ');
    assert.ok(text.includes('Guten Tag Alex Beispiel,'));
    assert.ok(text.includes('Frau Muster'));
    assert.ok(!text.includes('Deine Mathematiklehrkraft'));
    assert.equal(text.match(/Eigener\s+Einführungstext\./g)?.length, 180);
    assert.ok(text.includes('2 / 4 Punkte'));
  } finally { await reader.destroy(); }
});

test('Moodle und Papiermaterial erscheinen nur nach Auswahl, Moodle steht am Ende', async () => {
  for (const enabled of [false, true]) {
    const { reader } = await document('Alex Beispiel', { printedMaterial: enabled, moodleUrl: enabled ? 'https://moodle.example.org/' : '', moodleQr: true });
    try {
      const pages = await Promise.all(Array.from({ length: reader.numPages }, (_, i) => pageText(reader, i + 1)));
      const text = pages.join(' ');
      assert.equal(text.includes('Moodle'), enabled);
      assert.equal(text.includes('künstlicher Intelligenz (KI)'), enabled);
      assert.equal(text.includes('in Papierform erhalten'), enabled);
      assert.ok(!text.includes('So liest du'));
      assert.ok(!text.includes('Lehrkraft klärt'));
      assert.ok(text.includes('978-3-06-001035-6'));
      assert.ok(text.includes('Kannst du das zeichnen?'));
      if (enabled) {
        assert.ok(text.indexOf('Moodle-Kurs:') > text.indexOf('Ergänzend, freiwillig'));
        assert.ok(text.indexOf('Moodle-Kurs:') < text.indexOf('Mit freundlichen Grüßen'));
      }
    } finally { await reader.destroy(); }
  }
});

test('Alle Verständnisstufen haben passende Beispiele; alle Stufen und Ergebnisse bleiben auf einer gemeinsamen Übersichtsseite', async () => {
  const operationScores = [0, 4, 6, 11], numberScores = [0, 5, 8, 11];
  const operationExamples = ['8 − 3 = 5', '69 − 37 = 32', '10 · 8 − 62 = 18', '(40 − 6) : 2 = 17'];
  const numberExamples = ['3 Hunderter + 5 Zehner + 2 Einer', '61 190, 60 190, 59 190', '10 089', 'kleinste sechsstellige Zahl ist 100 009'];
  for (let i = 0; i < 4; i++) {
    const student = pupil('Alex Beispiel');
    student.scores.operationsverstaendnis = operationScores[i];
    student.scores.zahlenverstaendnis = numberScores[i];
    const pdf = await PDFDocument.create();
    await appendLetter(pdf, student, { fontBytes, texts: i === 3 ? { introduction: 'Lange Einleitung. '.repeat(240) } : {} });
    const reader = await getDocument({ data: await pdf.save(), useSystemFonts: false }).promise;
    try {
      const pages = await Promise.all(Array.from({ length: reader.numPages }, (_, n) => pageText(reader, n + 1)));
      const resultPage = pages.findIndex(text => text.includes('Deine Ergebnisse'));
      const result = pages[resultPage].replace(/\s+/g, ' ');
      for (const area of AREAS) assert.ok(result.includes(area.label), area.label);
      assert.ok(result.includes(operationExamples[i]), operationExamples[i]);
      assert.ok(result.includes(numberExamples[i]), numberExamples[i]);
      for (const level of ['Stufe 3', 'Stufe 2', 'Stufe 1b', 'Stufe 1a', 'Stufe 2b', 'Stufe 2a', 'Stufe 1']) assert.ok(result.includes(level), level);
      assert.ok(result.includes('Rechenverfahren'));
      assert.ok(result.includes('Ergebnis Ihres Kindes'));
      assert.equal((result.match(/✓/g) ?? []).length, 3);
      const content = await (await reader.getPage(resultPage + 1)).getTextContent();
      for (const item of content.items) if ('str' in item && item.str.trim()) {
        assert.ok(item.transform[4] >= 47 && item.transform[4] + item.width < 551, item.str);
        assert.ok(item.transform[5] >= 35 && item.transform[5] + item.height < 825, item.str);
      }
    } finally { await reader.destroy(); }
  }
});

test('Ohne Namen entfällt die persönliche Anrede, der Brief bleibt vollständig', async () => {
  const greeting = 'Liebe Eltern und Erziehungsberechtigte, liebe/r {name},';
  assert.equal(fillName(greeting, ''), 'Liebe Eltern und Erziehungsberechtigte,');
  assert.equal(fillName('die Ergebnisse von {name} bei', ''), 'die Ergebnisse Ihres Kindes bei');
  const { reader } = await document('');
  const text = (await pageText(reader, 1)) + (await pageText(reader, 2));
  assert.ok(!text.includes('{name}') && !text.includes('liebe/r'));
  assert.match(text, /Ergebnisrückmeldung für: _{10}/);
});
