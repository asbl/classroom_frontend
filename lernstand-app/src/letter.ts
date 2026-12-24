import { PDFDocument, rgb, type PDFPage } from 'pdf-lib';
import fontkit from '@pdf-lib/fontkit';
import QRCode from 'qrcode';
import { type Student } from './domain';
import { drawResults } from './letter-results';
import { PdfText, addLink, characterSet, createTextCache, needsFallback, type TextCache } from './pdf-text';
export interface LetterOptions { texts?: Partial<LetterTexts>; moodleUrl?: string; moodleQr?: boolean; materialQr?: boolean; printedMaterial?: boolean; fontBytes: Uint8Array; fallbackFontBytes?: Uint8Array }
export { validateMoodleUrl, resultColor, levelMeaning, levelExample, recommendations, LITERATURE, MODULE_LINKS, DZLM_LINK } from './letter-content';
import { resolveLetterTexts, type LetterTexts, validateMoodleUrl, recommendations, MODULE_LINKS, DZLM_LINK } from './letter-content';
/** Ohne Namen bleibt der Brief lesbar: die persönliche Anrede entfällt. */
export function fillName(text: string, name: string): string {
  if (name) return text.replaceAll('{name}', name);
  return text.replaceAll(', liebe/r {name}', '').replaceAll('von {name}', 'Ihres Kindes').replaceAll('{name}', 'Ihr Kind');
}
const MODULE_CODE_RE = /\bN\d+[A-Z]?\b/g;
const LINE_HEIGHT = 1.3, GAP_STEPS = [4, 3, 2, 1], QR_SIZE = 72, TOP_Y = 795, BOTTOM_Y = 82;
interface Block { value?: string; size?: number; keepNext?: boolean; pageBreak?: boolean; results?: boolean; link?: string; qr?: boolean; codeLinks?: boolean }
export async function appendLetter(pdf: PDFDocument, student: Student, options: LetterOptions, cache: TextCache = createTextCache()): Promise<void> {
  const moodle = validateMoodleUrl(options.moodleUrl);
  const texts = resolveLetterTexts(options.texts);
  const personalized = (key: keyof LetterTexts) => fillName(texts[key], student.name);
  pdf.registerFontkit(fontkit);
  const bytes = [options.fontBytes];
  if (needsFallback(student.name.normalize('NFC') + Object.values(texts).join('').replace(/\s/g, ''), options.fontBytes) && options.fallbackFontBytes) bytes.push(options.fallbackFontBytes);
  const fonts = await Promise.all(bytes.map(data => pdf.embedFont(data, { subset: true })));
  const printer = new PdfText(fonts, bytes.map(characterSet), cache);
  printer.validate(student.name);
  const blocks: Block[] = [];
  function text(value: string, size = 10, keepNext = false) { blocks.push({ value, size, keepNext }); }
  function heading(value: string) { blocks.push({ value, size: 11, keepNext: true }); }
  text(personalized('title'), 18);
  text(personalized('greeting'), 9.5);
  text(personalized('introduction'), 9);
  text(personalized('context'), 9);
  if (options.printedMaterial) text(personalized('printedMaterial'), 9);
  heading('So gelingt das Üben');
  text(personalized('practice'), 9);
  text(personalized('parents'), 9);
  text(personalized('subtractionInsight'), 9);
  heading('Weitere Übungen');
  text(personalized('recommendationsIntro'), 9, true);
  blocks.push({ value: DZLM_LINK, size: 8.5, keepNext: true, link: DZLM_LINK, qr: options.materialQr });
  for (const item of recommendations(student)) blocks.push({ value: item, size: 8.5, keepNext: false, codeLinks: true });
  for (const item of personalized('literature').split(/\n\s*\n/).filter(item => item.trim())) {
    const trimmed = item.trim();
    if (/^https?:\/\//.test(trimmed)) blocks.push({ value: trimmed, size: 8.5, keepNext: true, link: trimmed, qr: options.materialQr });
    else blocks.push({ value: item, size: 8.5, keepNext: true });
  }
  if (moodle) {
    text(personalized('moodle'), 9);
    blocks.push({ value: `Moodle-Kurs: ${moodle}`, size: 8.5, link: moodle, qr: options.moodleQr });
  }
  blocks.push({ value: personalized('encouragement'), size: 9, keepNext: true });
  text(personalized('closing'), 9);
  blocks.push({ pageBreak: true });
  blocks.push({ results: true });
  const resultsHeight = 690;
  const withLines = blocks.map(block => {
    const size = block.size ?? 10;
    const lines = block.value ? printer.wrap(block.value, size, block.qr ? 403 : 499) : [];
    return { ...block, size, lines };
  });
  // Default texts and options normally fit page 1 at the widest spacing; tighten it only for the
  // rare combination (long name, all optional blocks) that would otherwise spill onto a 3rd page.
  const pageOneEnd = withLines.findIndex(block => block.pageBreak);
  const available = TOP_Y - BOTTOM_Y;
  const layoutFor = (gap: number) => withLines.map(block => ({
    ...block, height: block.results ? resultsHeight : block.pageBreak ? 0 : Math.max(block.lines.length * block.size * LINE_HEIGHT, block.qr ? QR_SIZE : 0) + gap,
  }));
  let layout = layoutFor(GAP_STEPS[0]), chosenGap = GAP_STEPS[0];
  for (const gap of GAP_STEPS) {
    layout = layoutFor(gap);
    chosenGap = gap;
    const pageOneHeight = layout.slice(0, pageOneEnd < 0 ? layout.length : pageOneEnd).reduce((sum, block) => sum + block.height, 0);
    if (pageOneHeight <= available) break;
  }
  const pages: PDFPage[] = [];
  let page!: PDFPage, y = TOP_Y;
  function newPage() { page = pdf.addPage([595.28, 841.89]); pages.push(page); y = TOP_Y; }
  newPage();
  for (let i = 0; i < layout.length; i++) {
    const block = layout[i];
    if (block.pageBreak) { newPage(); continue; }
    let required = block.height;
    for (let j = i; layout[j].keepNext && layout[j + 1] && !layout[j + 1].pageBreak; j++) required += layout[j + 1].height;
    if (y - required < BOTTOM_Y && y < TOP_Y) newPage();
    const top = y;
    if (block.results) {
      printer.draw(page, 'Deine Ergebnisse', 48, 790, 20);
      const name = `Ergebnisrückmeldung für: ${student.name || '________________________'}`;
      const nameSize = printer.wrap(name, 9, 499).length > 2 ? 7 : 9;
      const nameLines = printer.wrap(name, nameSize, 499);
      nameLines.forEach((line, index) => printer.draw(page, line, 48, 773 - index * 11, nameSize));
      drawResults(page, printer, student);
      y = 90;
      continue;
    }
    let split = false;
    for (const line of block.lines) {
      if (y - block.size * LINE_HEIGHT < BOTTOM_Y) { newPage(); split = true; }
      printer.draw(page, line, 48, y, block.size);
      if (block.link) addLink(pdf, page, block.link, [48, y - 3, 48 + printer.width(line, block.size), y + block.size]);
      if (block.codeLinks) for (const match of line.matchAll(MODULE_CODE_RE)) {
        const url = MODULE_LINKS[match[0]];
        if (!url) continue;
        const offsetX = printer.width(line.slice(0, match.index), block.size), codeWidth = printer.width(match[0], block.size);
        addLink(pdf, page, url, [48 + offsetX, y - 3, 48 + offsetX + codeWidth, y + block.size]);
      }
      y -= block.size * LINE_HEIGHT;
    }
    if (block.qr && block.link) {
      const matrix = QRCode.create(block.link, { errorCorrectionLevel: 'M' }).modules;
      const cell = QR_SIZE / (matrix.size + 8), left = 543 - QR_SIZE, bottom = top - (QR_SIZE - 8);
      page.drawRectangle({ x: left, y: bottom, width: QR_SIZE, height: QR_SIZE, color: rgb(1, 1, 1) });
      for (let row = 0; row < matrix.size; row++) for (let col = 0; col < matrix.size; col++) if (matrix.get(row, col)) {
        page.drawRectangle({ x: left + (col + 4) * cell, y: bottom + (matrix.size + 3 - row) * cell, width: cell, height: cell, color: rgb(0, 0, 0) });
      }
      addLink(pdf, page, block.link, [left, bottom, left + QR_SIZE, bottom + QR_SIZE]);
    }
    y = split ? y - chosenGap : top - block.height;
  }
  for (const [i, p] of pages.entries()) {
    p.drawLine({ start: { x: 48, y: 70 }, end: { x: 547, y: 70 }, thickness: .5, color: rgb(.7, .75, .75) });
    const nameLines = printer.wrap(student.name, 7, 380);
    nameLines.forEach((line, n) => printer.draw(p, line, 48, 55 - n * 10, 7));
    printer.draw(p, `Brief · Seite ${i + 1} von ${pages.length}`, 440, 55, 7);
  }
}
