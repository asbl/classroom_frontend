import { test, expect, type Page } from '@playwright/test';
import { readdir, mkdtemp, mkdir, writeFile, readFile, rm } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import path from 'node:path';
import * as XLSX from 'xlsx';
import { PDFDocument } from 'pdf-lib';
import { unzipSync } from 'fflate';
import { AREAS } from '../src/domain';
import { makeTemplate } from '../src/import';
let fixture: string;
let folder: string;
let xlsx: string;
test.beforeAll(async () => {
  fixture = await mkdtemp(path.join(tmpdir(), 'lernstand-test-'));
  folder = path.join(fixture, 'material');
  for (const area of AREAS) for (const level of area.levels) {
    const dir = path.join(folder, area.id, level); await mkdir(dir, { recursive: true });
    for (const n of [1, 2]) {
      const pdf = await PDFDocument.create();
      for (let i = 0; i < n; i++) { const page = pdf.addPage(); page.drawText(`Synthetic test: ${area.id}, PDF ${n}, page ${i+1}`); }
      await writeFile(path.join(dir, `0${n}-uebung.pdf`), await pdf.save());
    }
  }
  const wb = XLSX.read(makeTemplate()); const ws = wb.Sheets['schriftliches Rechnen'];
  for (let i = 0; i < 30; i++) { const row = i + 3; ws[`A${row}`] = { t:'s', v: i < 2 ? 'Max M.' : `Kind ${i}` }; for (const area of AREAS) ws[`${area.column}${row}`] = { t: 'n', v: i % (area.max + 1) }; }
  ws['!ref'] = 'A1:N32';
  xlsx = path.join(fixture, 'klasse.xlsx');
  await writeFile(xlsx, Buffer.from(XLSX.write(wb, { type: 'array', bookType: 'xlsx' })));
});
test.afterAll(async () => { await rm(fixture, { recursive: true, force: true }); });
async function ready(page: Page) {
  await page.goto('/');
  await expect(page.getByLabel('Excel-Datei auswählen')).toBeEnabled();
}
async function loadMaterials(page: Page) {
  await page.getByText('Eigenen Materialordner verwenden', { exact: true }).click();
  await page.locator('#solutions').check();
  await page.getByLabel('Materialordner auswählen').setInputFiles(folder);
  await expect(page.getByText('28 Material-PDFs lokal eingelesen.', { exact: false })).toBeVisible();
}
test('Materialstand folgt dem geladenen Bestand und wird beim Zurücksetzen wiederhergestellt', async ({ page }) => {
  await page.route('**/catalog.json', async route => {
    const response = await route.fetch();
    const catalog = await response.json();
    await route.fulfill({ json: { ...catalog, materialUpdatedAt: '2026-09-23T19:12:00.000Z' } });
  });
  await ready(page);
  await expect(page.locator('#material-date')).toHaveText('Stand des Materials: 23.9.2026');
  await loadMaterials(page);
  await expect(page.locator('#material-date')).not.toContainText('unbekannt');
  await page.getByRole('button', { name: 'Alles zurücksetzen' }).click();
  await expect(page.locator('#material-date')).toHaveText('Stand des Materials: 23.9.2026');
});
test('30 Schüler, vier Umfangsmodi, ZIP-Download und keine Übertragung oder Speicherung', async ({ page, context }) => {
  const requests: { url: string; method: string; body: string | null }[] = [];
  const errors: string[] = [];
  page.on('request', r => requests.push({ url: r.url(), method: r.method(), body: r.postData() }));
  page.on('pageerror', e => errors.push(e.message));
  await ready(page);
  await loadMaterials(page);
  const before = requests.length;
  await page.getByLabel('Excel-Datei auswählen').setInputFiles(xlsx);
  await expect(page.getByText('30 Schüler erkannt.', { exact: false })).toBeVisible();
  await expect(page.locator('tbody tr')).toHaveCount(30);
  await expect(page.locator('tbody tr').first()).toContainText('15 Seiten');
  await page.getByRole('radio', { name: 'Gleiche Anzahl' }).check();
  await expect(page.locator('tbody tr').first()).toContainText('5 Seiten');
  await page.getByLabel('PDF-Anzahl Division').selectOption('2');
  await expect(page.locator('tbody tr').first()).toContainText('7 Seiten');
  await page.getByRole('radio', { name: 'Gleiches Seitenziel' }).check();
  await expect(page.locator('tbody tr').first()).toContainText('12 Seiten');
  await page.locator('#target').fill('1'); await page.locator('#target').dispatchEvent('change');
  await expect(page.locator('tbody tr').first()).toContainText('+4 zum Ziel');
  await page.locator('tbody tr').first().getByRole('button', { name: 'Material für Max M. anpassen' }).click();
  await page.locator('.editor fieldset').first().locator('input').first().uncheck();
  await expect(page.getByRole('radio', { name: 'Individuell auswählen' })).toBeChecked();
  await expect(page.locator('#export')).toBeDisabled();
  await page.locator('.editor fieldset').first().locator('input').nth(1).check();
  await expect(page.locator('#export')).toBeEnabled();
  const downloadPromise = page.waitForEvent('download');
  await page.locator('#export').click();
  const download = await downloadPromise;
  const zip = unzipSync(await readFile((await download.path())!));
  expect(Object.keys(zip)).toHaveLength(30);
  expect(zip['max_m.pdf']).toBeTruthy(); expect(zip['max_m_2.pdf']).toBeTruthy();
  expect((await PDFDocument.load(zip['max_m.pdf'])).getPageCount()).toBe(9);
  expect((await PDFDocument.load(zip['max_m_2.pdf'])).getPageCount()).toBe(8);
  for (const request of requests.slice(before)) {
    const url = new URL(request.url);
    expect(url.origin).toBe(new URL(page.url()).origin);
    expect(url.pathname).toMatch(/^\/assets\/DejaVuSans-[\w-]+\.ttf$/);
    expect(request.method).toBe('GET'); expect(request.body).toBeNull();
  }
  expect(await page.evaluate(async () => ({ local: localStorage.length, session: sessionStorage.length, db: (await indexedDB.databases()).length }))).toEqual({ local: 0, session: 0, db: 0 });
  expect(await context.cookies()).toEqual([]);
  expect(errors).toEqual([]);
  await page.screenshot({ path: 'test-results/desktop.png', fullPage: true });
  await page.locator('#reset').click();
  await expect(page.locator('tbody tr')).toHaveCount(0);
  await expect(page.locator('#download')).toHaveCount(0);
  await expect(page.getByText('Max M.', { exact: true })).toHaveCount(0);
});
test('Fehlendes Material, leere Originalvorlage und Download der neuen Vorlage', async ({ page }) => {
  await ready(page);
  await page.getByLabel('Excel-Datei auswählen').setInputFiles(xlsx);
  await expect(page.locator('#export')).toBeDisabled();
  await page.locator('#moodle-url').fill('https://moodle.example.org/course/view.php?id=42');
  const lettersPromise = page.waitForEvent('download');
  await page.locator('#letters').click();
  const letters = unzipSync(await readFile((await (await lettersPromise).path())!));
  expect(Object.keys(letters)).toHaveLength(30);
  expect((await PDFDocument.load(letters['max_m.pdf'])).getPageCount()).toBe(3);
  await expect(page.locator('tbody tr').first()).toContainText('Mindestens eine PDF');
  await page.getByLabel('Excel-Datei auswählen').setInputFiles(path.resolve('temp/Lernstand21-Vorlage.xlsx'));
  await expect(page.getByRole('alert')).toContainText('Keine ausgefüllten Schülerzeilen');
  await expect(page.locator('tbody tr')).toHaveCount(0);
  const promise = page.waitForEvent('download'); await page.locator('#template').click();
  const result = XLSX.read(await readFile((await (await promise).path())!));
  expect(result.SheetNames).toContain('schriftliches Rechnen');
});
test('Mobile Ansicht: lokale Materialien und Eingaben erreichbar', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await ready(page); await loadMaterials(page);
  await page.getByLabel('Excel-Datei auswählen').setInputFiles(xlsx);
  await expect(page.locator('tbody tr')).toHaveCount(30);
  await expect(page.locator('#export')).toBeEnabled();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  await page.screenshot({ path: 'test-results/mobile.png', fullPage: true });
});

test('100 Briefe mit Fortschritt, erneutem Download und unveränderten Klassendaten', async ({ page }, testInfo) => {
  test.setTimeout(120_000);
  await ready(page);
  const wb = XLSX.read(makeTemplate()), ws = wb.Sheets['schriftliches Rechnen'];
  for (let i = 0; i < 100; i++) {
    ws[`A${i + 3}`] = { t: 's', v: `Audit Kind ${i}` };
    for (const area of AREAS) ws[`${area.column}${i + 3}`] = { t: 'n', v: 0 };
  }
  ws.A3 = { t: 's', v: '王小明' };
  ws['!ref'] = 'A1:N102';
  await page.locator('#xlsx').setInputFiles({ name: '100-schueler.xlsx', mimeType: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', buffer: Buffer.from(XLSX.write(wb, { type: 'array', bookType: 'xlsx' })) });
  await expect(page.locator('tbody tr')).toHaveCount(100);
  const start = Date.now(), promise = page.waitForEvent('download', { timeout: 100_000 });
  await page.locator('#letters').click();
  await expect(page.getByRole('progressbar')).toBeVisible();
  await expect(page.locator('#progress-label')).toContainText('von 100 PDFs erstellt');
  const bytes = await readFile((await (await promise).path())!);
  const seconds = (Date.now() - start) / 1000;
  await testInfo.attach('export-laufzeit', { body: `${seconds} Sekunden für 100 Briefe`, contentType: 'text/plain' });
  console.log(`100 Briefe: ${seconds.toFixed(1)} Sekunden`);
  const zip = unzipSync(bytes);
  expect(Object.keys(zip)).toHaveLength(100);
  expect(zip['schueler.pdf']).toBeTruthy();
  expect((await PDFDocument.load(zip['audit_kind_99.pdf'])).getPageCount()).toBe(3);
  await expect(page.locator('tbody tr')).toHaveCount(100);
  await expect(page.locator('#download-letters')).toBeVisible();
  const repeat = page.waitForEvent('download');
  await page.locator('#download-letters').click();
  expect(await readFile((await (await repeat).path())!)).toEqual(bytes);
  await expect(page.getByRole('progressbar')).toHaveCount(0);
  await page.locator('#moodle-url').fill('https://moodle.example.org/course/view.php?id=9');
  await expect(page.locator('#download-letters')).toHaveCount(0);
});

test('Stillstehender Export erhält Klasse, Moodle und Materialauswahl; Wiederholen lädt Material wieder', async ({ page }) => {
  await page.addInitScript(() => {
    const NativeWorker = window.Worker;
    let stall = true;
    window.Worker = class extends NativeWorker {
      postMessage(message: any, options?: StructuredSerializeOptions | Transferable[]) {
        if (message.type === 'export' && stall) { stall = false; return; }
        if (Array.isArray(options)) super.postMessage(message, options); else super.postMessage(message, options);
      }
    };
  });
  await ready(page); await loadMaterials(page);
  const wb = XLSX.read(await readFile(xlsx)); wb.Sheets['schriftliches Rechnen']['!ref'] = 'A1:N3';
  await page.locator('#xlsx').setInputFiles({ name: 'ein-kind.xlsx', mimeType: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', buffer: Buffer.from(XLSX.write(wb, { type: 'array', bookType: 'xlsx' })) });
  await expect(page.locator('tbody tr')).toHaveCount(1);
  await page.locator('#moodle-url').fill('https://moodle.example.org/course/view.php?id=7');
  await page.locator('#moodle-qr').check();
  await page.getByRole('radio', { name: 'Gleiche Anzahl' }).check();
  await expect(page.locator('tbody tr').first()).toContainText('5 Seiten');
  await page.clock.install();
  await page.locator('#export').click();
  await page.clock.fastForward(120_001);
  await expect(page.getByRole('alert')).toContainText('keinen Fortschritt');
  await expect(page.locator('tbody tr')).toHaveCount(1);
  await expect(page.locator('tbody tr').first()).toContainText('5 Seiten');
  await expect(page.locator('#moodle-url')).toHaveValue('https://moodle.example.org/course/view.php?id=7');
  await expect(page.locator('#moodle-qr')).toBeChecked();
  await expect(page.getByRole('radio', { name: 'Gleiche Anzahl' })).toBeChecked();
  const promise = page.waitForEvent('download'); await page.locator('#export').click();
  const zip = unzipSync(await readFile((await (await promise).path())!));
  expect((await PDFDocument.load(zip['max_m.pdf'])).getPageCount()).toBe(8);
  await expect(page.locator('#download')).toBeVisible();
});

test('Fortschritt verlängert den Export-Watchdog; Abbrechen erhält die Klasse', async ({ page }) => {
  await page.addInitScript(() => {
    const NativeWorker = window.Worker;
    window.Worker = class extends NativeWorker {
      postMessage(message: any, options?: StructuredSerializeOptions | Transferable[]) {
        if (message.type === 'letters') {
          setTimeout(() => this.dispatchEvent(new MessageEvent('message', { data: { id: message.id, progress: { done: 1, total: 30 } } })), 60_000);
          return;
        }
        if (Array.isArray(options)) super.postMessage(message, options); else super.postMessage(message, options);
      }
    };
  });
  await ready(page);
  await page.locator('#xlsx').setInputFiles(xlsx);
  await expect(page.locator('tbody tr')).toHaveCount(30);
  await page.clock.install();
  await page.locator('#letters').click();
  await page.clock.fastForward(60_001);
  await expect(page.locator('#progress-label')).toHaveText('1 von 30 PDFs erstellt');
  await page.clock.fastForward(70_000);
  await expect(page.getByRole('progressbar')).toBeVisible();
  await expect(page.getByRole('alert')).toHaveCount(0);
  await page.locator('#cancel').click();
  await expect(page.getByRole('alert')).toContainText('Export abgebrochen');
  await expect(page.locator('tbody tr')).toHaveCount(30);
  await expect(page.locator('#letters')).toBeEnabled();
});

test('Brieftexte anpassen und ZIP-Inhalt zwischen Briefen, Material und beidem wechseln', async ({ page }) => {
  await ready(page);
  await page.getByLabel('Excel-Datei auswählen').setInputFiles(xlsx);
  await expect(page.locator('#export')).toBeDisabled();
  await page.locator('#export-content').selectOption('letters');
  await expect(page.locator('#export')).toBeEnabled();
  await page.getByText('Elternbrief anpassen', { exact: true }).click();
  await page.getByLabel('Grußformel', { exact: true }).fill('Viele Grüße\nFrau Muster');
  await page.getByLabel('Übungsmaterial wurde schriftlich ausgeteilt', { exact: true }).check();
  const first = page.waitForEvent('download');
  await page.locator('#export').click();
  const letters = unzipSync(await readFile((await (await first).path())!));
  expect(Object.keys(letters)).toHaveLength(30);
  expect((await PDFDocument.load(letters['max_m.pdf'])).getPageCount()).toBe(3);
  const { getDocument } = await import('pdfjs-dist/legacy/build/pdf.mjs');
  const reader = await getDocument({ data: new Uint8Array(letters['max_m.pdf']), useSystemFonts: false }).promise;
  try {
    const content = await (await reader.getPage(reader.numPages)).getTextContent();
    expect(content.items.filter(item => 'str' in item).map(item => item.str).join(' ')).toContain('Frau Muster');
    const practice = await (await reader.getPage(2)).getTextContent();
    expect(practice.items.filter(item => 'str' in item).map(item => item.str).join(' ')).toContain('künstlicher Intelligenz (KI)');
  } finally { await reader.destroy(); }
  await expect(page.locator('#printed-material')).toBeChecked();
  await page.getByText('Elternbrief anpassen', { exact: true }).click();
  await expect(page.getByLabel('Grußformel', { exact: true })).toHaveValue('Viele Grüße\nFrau Muster');
  await page.getByLabel('Grußformel', { exact: true }).fill('Mit besten Grüßen');
  await expect(page.locator('#download-letters')).toHaveCount(0);
  await loadMaterials(page);
  for (const [mode, pages] of [['materials', 15], ['both', 18]] as const) {
    await page.locator('#export-content').selectOption(mode);
    const download = page.waitForEvent('download');
    await page.locator('#export').click();
    const files = unzipSync(await readFile((await (await download).path())!));
    expect(Object.keys(files)).toHaveLength(30);
    expect((await PDFDocument.load(files['max_m.pdf'])).getPageCount()).toBe(pages);
  }
  await page.locator('#reset').click();
  await expect(page.getByLabel('Excel-Datei auswählen')).toBeEnabled();
  await page.getByLabel('Excel-Datei auswählen').setInputFiles(xlsx);
  await page.getByText('Elternbrief anpassen', { exact: true }).click();
  await expect(page.getByLabel('Grußformel', { exact: true })).toHaveValue('Mit freundlichen Grüßen\nDeine Mathematiklehrkraft');
  await expect(page.locator('#printed-material')).not.toBeChecked();
});

test('Beispielbrief und editierbare Vorschau schon vor dem Import; Änderungen gehen in den Klassenbrief', async ({ page }) => {
  await ready(page);
  const sample = page.getByRole('link', { name: 'Beispielbrief (PDF) ansehen' });
  await expect(sample).toBeVisible();
  const response = await page.request.get((await sample.getAttribute('href'))!);
  expect(response.ok()).toBe(true);
  expect(response.headers()['content-type']).toContain('application/pdf');
  const { getDocument } = await import('pdfjs-dist/legacy/build/pdf.mjs');
  async function text(bytes: Uint8Array) {
    const reader = await getDocument({ data: new Uint8Array(bytes), useSystemFonts: false }).promise;
    try {
      const pages = await Promise.all(Array.from({ length: reader.numPages }, async (_, i) => {
        const content = await (await reader.getPage(i + 1)).getTextContent();
        return content.items.filter(item => 'str' in item).map(item => item.str).join(' ');
      }));
      return pages.join(' ').replace(/\s+/g, ' ');
    } finally { await reader.destroy(); }
  }
  expect(await text(await response.body())).toContain('Alex Beispiel');
  await page.getByText('Elternbrief anpassen', { exact: true }).click();
  await page.getByLabel('Anrede', { exact: true }).fill('Guten Tag {name}!');
  await page.getByLabel('Hefte und ergänzende Literatur', { exact: true }).fill('Eigene Literaturempfehlung');
  await page.getByLabel('Grußformel', { exact: true }).fill('Beste Grüße von Frau Muster');
  const previewDownload = page.waitForEvent('download');
  await page.locator('#preview-letter').click();
  const preview = await previewDownload;
  expect(preview.suggestedFilename()).toBe('beispielbrief-angepasst.pdf');
  const contents = await text(await readFile((await preview.path())!));
  expect(contents).toContain('Guten Tag Alex Beispiel!');
  expect(contents).toContain('Eigene Literaturempfehlung');
  expect(contents).toContain('Beste Grüße von Frau Muster');
  expect(contents).not.toContain('978-3-06-007511-9');
  await expect(page.locator('#preview-download')).toBeVisible();
  await page.getByText('Elternbrief anpassen', { exact: true }).click();
  await page.getByLabel('Grußformel', { exact: true }).fill('Beste Grüße von Herrn Beispiel');
  await expect(page.locator('#preview-download')).toHaveCount(0);
  await page.getByLabel('Excel-Datei auswählen').setInputFiles(xlsx);
  const classDownload = page.waitForEvent('download');
  await page.locator('#letters').click();
  const files = unzipSync(await readFile((await (await classDownload).path())!));
  const letter = await text(files['max_m.pdf']);
  expect(letter).toContain('Guten Tag Max M.!');
  expect(letter).toContain('Beste Grüße von Herrn Beispiel');
  expect(letter).toContain('Eigene Literaturempfehlung');
  expect(letter).not.toContain('Alex Beispiel');
  const afterImport = page.waitForEvent('download');
  await page.locator('#preview-letter').click();
  const example = await text(await readFile((await (await afterImport).path())!));
  expect(example).toContain('Alex Beispiel');
  expect(example).not.toContain('Max M.');
  await page.locator('#reset').click();
  await expect(page.locator('#preview-download')).toHaveCount(0);
});

test('Kompletter Materialbestand lässt sich ohne Upload als ZIP herunterladen', async ({ page }) => {
  await ready(page);
  const downloadPromise = page.waitForEvent('download');
  await page.getByRole('link', { name: 'Komplettes Material als ZIP herunterladen' }).click();
  const download = await downloadPromise;
  expect(download.suggestedFilename()).toBe('foerdermaterial-komplett.zip');
  const archive = unzipSync(await readFile((await download.path())!));
  const source = path.resolve('.e2e-material');
  const files = (await readdir(source, { recursive: true })).filter(file => /\.pdf$/i.test(file));
  expect(files.length).toBeGreaterThan(0);
  expect(Object.keys(archive).sort()).toEqual(files.map(file => `foerdermaterial/${file}`).sort());
  for (const file of files) expect(Buffer.from(archive[`foerdermaterial/${file}`])).toEqual(await readFile(path.join(source, file)));
  await expect(page.getByLabel('Excel-Datei auswählen')).toHaveValue('');
  await expect(page.getByLabel('Materialordner auswählen')).toHaveValue('');
});
