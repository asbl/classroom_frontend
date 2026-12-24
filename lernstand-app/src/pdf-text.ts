import bidiFactory from 'bidi-js';
import { PDFDocument, PDFHexString, PDFName, PDFString, PDFOperator, PDFOperatorNames, type PDFFont, type PDFPage } from 'pdf-lib';
import fontkit from '@pdf-lib/fontkit';

const bidi = bidiFactory();
const coverage = new WeakMap<Uint8Array, Set<number>>();
export function characterSet(bytes: Uint8Array): Set<number> {
  let set = coverage.get(bytes);
  if (!set) { set = new Set(fontkit.create(bytes).characterSet); coverage.set(bytes, set); }
  return set;
}
export function needsFallback(text: string, bytes: Uint8Array): boolean {
  const set = characterSet(bytes);
  return Array.from(text.normalize('NFC')).some(char => !set.has(char.codePointAt(0)!));
}
export interface TextCache { runs: Map<string, Run[]>; widths: Map<string, number>; lines: Map<string, string[]> }
export function createTextCache(): TextCache { return { runs: new Map(), widths: new Map(), lines: new Map() }; }
interface Run { text: string; fontIndex: number; position: number; rtl: boolean }

/** Each export owns its cache; names and text are never kept across exports. */
export class PdfText {
  constructor(private fonts: PDFFont[], private sets: Set<number>[], private cache: TextCache) {}
  private fontIndex(char: string): number {
    const code = char.codePointAt(0)!;
    const index = this.sets.findIndex(set => set.has(code));
    if (index < 0) throw new Error(`Das Zeichen „${char}“ (U+${code.toString(16).toUpperCase()}) kann mit den verfügbaren Schriften nicht dargestellt werden. Bitte Namen und Brieftexte prüfen. Es wurde kein unvollständiger Brief ausgegeben.`);
    return index;
  }
  validate(text: string) { for (const char of text.normalize('NFC')) this.fontIndex(char); }
  private runs(text: string): Run[] {
    const cached = this.cache.runs.get(text);
    if (cached) return cached;
    // Fontkit shapes Arabic/Hebrew within a run. UAX #9 orders runs in mixed text.
    const embedding = bidi.getEmbeddingLevels(text, 'ltr');
    const indices = bidi.getReorderedIndices(text, embedding);
    const visual = new Map(indices.map((logical, position) => [logical, position]));
    const mirrors = bidi.getMirroredCharactersMap(text, embedding);
    const runs: Run[] = [];
    let offset = 0, previousLevel = -1;
    for (const char of text) {
      const level = embedding.levels[offset];
      const fontIndex = this.fontIndex(char);
      let run = runs[runs.length - 1];
      if (!run || run.fontIndex !== fontIndex || level !== previousLevel) {
        run = { text: '', fontIndex, position: visual.get(offset)!, rtl: !!(level % 2) }; runs.push(run);
      }
      run.text += mirrors.get(offset) ?? char;
      run.position = Math.min(run.position, visual.get(offset)!);
      previousLevel = level; offset += char.length;
    }
    const ordered = runs.sort((a, b) => a.position - b.position).map(run => {
      // Fontkit infers direction from script; punctuation-only RTL runs need reversal.
      if (run.rtl && !/[\p{Script=Arabic}\p{Script=Hebrew}]/u.test(run.text)) return { ...run, text: Array.from(run.text).reverse().join('') };
      return run;
    });
    this.cache.runs.set(text, ordered);
    return ordered;
  }
  private runWidth(run: Run, size: number): number {
    const key = `run:${run.fontIndex}:${size}:${run.text}`;
    let width = this.cache.widths.get(key);
    if (width === undefined) { width = this.fonts[run.fontIndex].widthOfTextAtSize(run.text, size); this.cache.widths.set(key, width); }
    return width;
  }
  width(text: string, size: number): number {
    const key = `${size}:${text}`;
    let value = this.cache.widths.get(key);
    if (value === undefined) {
      value = this.runs(text).reduce((sum, run) => sum + this.runWidth(run, size), 0);
      this.cache.widths.set(key, value);
    }
    return value;
  }
  wrap(value: string, size: number, width: number): string[] {
    const text = value.normalize('NFC');
    const key = `${size}:${width}:${text}`;
    const cached = this.cache.lines.get(key);
    if (cached) return cached;
    const result: string[] = [];
    for (const paragraph of text.split('\n')) {
      let line = '';
      for (const word of paragraph.split(/\s+/).filter(Boolean)) {
        const candidate = line ? `${line} ${word}` : word;
        if (this.width(candidate, size) <= width) { line = candidate; continue; }
        if (line) { result.push(line); line = ''; }
        if (this.width(word, size) <= width) { line = word; continue; }
        // Only overlong words/URLs need grapheme-level splitting.
        for (const { segment } of new Intl.Segmenter('de', { granularity: 'grapheme' }).segment(word)) {
          if (line && this.width(line + segment, size) > width) { result.push(line); line = ''; }
          line += segment;
        }
      }
      if (line || !paragraph) result.push(line);
    }
    this.cache.lines.set(key, result);
    return result;
  }
  draw(page: PDFPage, text: string, x: number, y: number, size: number) {
    const normalized = text.normalize('NFC');
    // ActualText preserves logical spelling for copying, searching and text readers,
    // while the visual runs preserve the correct mixed-script reading direction.
    page.pushOperators(PDFOperator.of(PDFOperatorNames.BeginMarkedContentSequence, [PDFName.of('Span'), `<< /ActualText ${PDFHexString.fromText(normalized)} >>`]));
    for (const run of this.runs(normalized)) {
      page.drawText(run.text, { x, y, size, font: this.fonts[run.fontIndex] });
      x += this.runWidth(run, size);
    }
    page.pushOperators(PDFOperator.of(PDFOperatorNames.EndMarkedContent));
  }
}
export function addLink(pdf: PDFDocument, page: PDFPage, url: string, rect: number[]) {
  const annotation = pdf.context.register(pdf.context.obj({ Type: 'Annot', Subtype: 'Link', Rect: rect, Border: [0, 0, 0], A: { Type: 'Action', S: 'URI', URI: PDFString.of(url) } }));
  page.node.addAnnot(annotation);
}
