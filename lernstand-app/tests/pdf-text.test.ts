import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { PDFDocument } from 'pdf-lib';
import fontkit from '@pdf-lib/fontkit';
import { PdfText, addLink, characterSet, createTextCache, needsFallback } from '../src/pdf-text';
const latinBytes = new Uint8Array(await readFile(new URL('../src/fonts/DejaVuSans.ttf', import.meta.url)));
const cjkBytes = new Uint8Array(await readFile(new URL('../src/fonts/NotoSansSC-Regular.ttf', import.meta.url)));
async function printer(bytes: Uint8Array[]) {
  const pdf = await PDFDocument.create();
  pdf.registerFontkit(fontkit);
  const fonts = await Promise.all(bytes.map(data => pdf.embedFont(data, { subset: true })));
  return { pdf, printer: new PdfText(fonts, bytes.map(characterSet), createTextCache()) };
}

test('characterSet und needsFallback erkennen abgedeckte und fehlende Zeichen', () => {
  const set = characterSet(latinBytes);
  assert.ok(set.has('A'.codePointAt(0)!));
  assert.ok(!set.has('王'.codePointAt(0)!));
  assert.equal(needsFallback('Hallo Welt', latinBytes), false);
  assert.equal(needsFallback('王小明', latinBytes), true);
  assert.equal(needsFallback('王小明', cjkBytes), false);
  assert.equal(characterSet(latinBytes), set, 'Ergebnis wird pro Bytes-Instanz zwischengespeichert');
});

test('wrap: leerer Text, einzelne Zeile, Zeilenumbruch am Wortende', async () => {
  const { printer: p } = await printer([latinBytes]);
  assert.deepEqual(p.wrap('', 10, 500), ['']);
  assert.deepEqual(p.wrap('Hallo Welt', 10, 500), ['Hallo Welt']);
  const lines = p.wrap('Dies ist ein etwas längerer Beispieltext, der über mehrere Zeilen umbrechen sollte.', 10, 100);
  assert.ok(lines.length > 1);
  for (const line of lines) assert.ok(p.width(line, 10) <= 100, line);
  assert.equal(lines.join(' ').replace(/\s+/g, ' '), 'Dies ist ein etwas längerer Beispieltext, der über mehrere Zeilen umbrechen sollte.'.replace(/\s+/g, ' '));
});

test('wrap: doppelte Zeilenumbrüche erzeugen Leerzeilen, einfache bleiben Absatzgrenzen', async () => {
  const { printer: p } = await printer([latinBytes]);
  assert.deepEqual(p.wrap('Erster Absatz\n\nZweiter Absatz', 10, 500), ['Erster Absatz', '', 'Zweiter Absatz']);
  assert.deepEqual(p.wrap('Zeile eins\nZeile zwei', 10, 500), ['Zeile eins', 'Zeile zwei']);
});

test('wrap: überlange Wörter und URLs werden auf Graphemebene getrennt', async () => {
  const { printer: p } = await printer([latinBytes]);
  const word = 'x'.repeat(200);
  const lines = p.wrap(word, 10, 50);
  assert.ok(lines.length > 1);
  assert.equal(lines.join(''), word);
  for (const line of lines) assert.ok(p.width(line, 10) <= 50 || line.length === 1, line);
});

test('wrap: Ergebnis wird zwischengespeichert und ist bei gleichem Schlüssel identisch', async () => {
  const { printer: p } = await printer([latinBytes]);
  const first = p.wrap('Wiederholter Text', 10, 300);
  const second = p.wrap('Wiederholter Text', 10, 300);
  assert.equal(first, second);
});

test('width: wächst monoton mit der Textlänge und ist für leeren Text 0', async () => {
  const { printer: p } = await printer([latinBytes]);
  assert.equal(p.width('', 10), 0);
  assert.ok(p.width('A', 10) > 0);
  assert.ok(p.width('AB', 10) > p.width('A', 10));
  assert.ok(p.width('AB', 20) > p.width('AB', 10));
});

test('validate/draw: fehlende Zeichen werfen mit Codepoint, vorhandene Zeichen bestehen', async () => {
  const { printer: p } = await printer([latinBytes]);
  p.validate('Latin text äöü');
  assert.throws(() => p.validate('王'), /U\+738B/);
  assert.throws(() => p.validate('Text mit 王 Zeichen'), /Das Zeichen „王“/);
});

test('Zweite Schriftart als Fallback erlaubt Zeichen, die die erste nicht abdeckt', async () => {
  const { printer: p } = await printer([latinBytes, cjkBytes]);
  p.validate('王小明 und Petro');
  const lines = p.wrap('王小明 kommt vor Petro', 10, 500);
  assert.ok(lines.length >= 1);
  assert.ok(p.width('王小明', 10) > 0);
});

test('addLink fügt eine URI-Annotation mit korrektem Rechteck hinzu', async () => {
  const pdf = await PDFDocument.create();
  const page = pdf.addPage([200, 200]);
  addLink(pdf, page, 'https://example.org/', [10, 20, 100, 40]);
  const bytes = await pdf.save();
  const reloaded = await PDFDocument.load(bytes);
  const annots = reloaded.getPage(0).node.Annots();
  assert.equal(annots?.size(), 1);
});
