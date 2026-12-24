/// <reference lib="webworker" />
import { PDFDocument } from 'pdf-lib';
import { appendLetter } from './letter';
import { exampleStudent } from './letter-example';
import { parseWorkbook, makeTemplate } from './import';
import { resolveLetterTexts } from './letter-content';
import { needsFallback } from './pdf-text';
import { exportZip } from './export';
import { createPlans, LIMITS, isSolutionPath, parseMaterialPath, sortMaterials, missingMaterials, type Material } from './domain';
const ctx = self as unknown as DedicatedWorkerGlobalScope;
let fontBytes: Uint8Array | undefined, fallbackFontBytes: Uint8Array | undefined;
const buffers = new Map<string, Uint8Array>();
ctx.onmessage = async ({ data }) => {
  const { id, type } = data;
  try {
    let result: unknown;
    if (type === 'import') result = parseWorkbook(await (data.file as File).arrayBuffer());
    else if (type === 'template') result = makeTemplate();
    else if (type === 'plans') result = createPlans(data.students, data.materials, data.mode, data.counts, data.target);
    else if (type === 'materials') {
      const staged = new Map<string, Uint8Array>();
      const materials: Material[] = [], issues: string[] = [];
      let total = 0;
      const files = data.files as { id: string; path?: string; bytes?: ArrayBuffer; file?: File; material?: Material }[];
      if (files.length > LIMITS.materialCount) throw new Error('Höchstens 150 Material-PDFs möglich.');
      for (const entry of files) {
        if (isSolutionPath(entry.path ?? entry.material?.name ?? '')) continue;
        const parsed = entry.material ?? parseMaterialPath(entry.path!);
        if (!parsed) { issues.push(`Nicht zugeordnet: ${entry.path}`); continue; }
        const bytes = new Uint8Array(entry.bytes ?? await entry.file!.arrayBuffer());
        total += bytes.length;
        if (total > LIMITS.materialBytes) throw new Error('Der Materialbestand darf höchstens 80 MB groß sein.');
        let pdf: PDFDocument;
        try { pdf = await PDFDocument.load(bytes); }
        catch { throw new Error(`Beschädigte oder geschützte PDF: ${parsed.name}`); }
        const pages = pdf.getPageCount();
        if (pages < 1 || pages > LIMITS.pagesPerPdf) throw new Error(`PDF muss 1 bis 100 Seiten enthalten: ${parsed.name}`);
        materials.push({ ...parsed, id: entry.id, pages });
        staged.set(entry.id, bytes);
      }
      buffers.clear();
      for (const [key, value] of staged) buffers.set(key, value);
      result = { materials: sortMaterials(materials), issues: [...issues, ...missingMaterials(materials)] };
    } else if (type === 'export' || type === 'letters' || type === 'preview') {
      const plans = type === 'preview' ? [{ student: exampleStudent(), selected: [] }] : data.plans;
      ctx.postMessage({ id, progress: { done: 0, total: plans.length } });
      const includeLetter = type === 'preview' || type === 'letters' || data.includeLetter !== false;
      const texts = includeLetter ? resolveLetterTexts(data.letterTexts) : undefined;
      if (includeLetter && !fontBytes) {
        const response = await fetch(new URL('./fonts/DejaVuSans.ttf', import.meta.url));
        if (!response.ok) throw new Error('Die Schrift für die Briefe konnte nicht geladen werden.');
        fontBytes = new Uint8Array(await response.arrayBuffer());
      }
      if (includeLetter && (needsFallback(Object.values(texts!).join('').replace(/\s/g, ''), fontBytes!) || plans.some((plan: { student: { name: string } }) => needsFallback(plan.student.name, fontBytes!))) && !fallbackFontBytes) {
        const response = await fetch(new URL('./fonts/NotoSansSC-Regular.ttf', import.meta.url));
        if (!response.ok) throw new Error('Die zusätzliche Schrift für Namen konnte nicht geladen werden. Bitte erneut versuchen.');
        fallbackFontBytes = new Uint8Array(await response.arrayBuffer());
      }
      const options = includeLetter ? { texts, moodleUrl: data.moodleUrl, moodleQr: data.moodleQr, materialQr: data.materialQr, printedMaterial: data.printedMaterial, fontBytes: fontBytes!, fallbackFontBytes } : undefined;
      let bytes: Uint8Array;
      if (type === 'preview') {
        const pdf = await PDFDocument.create();
        pdf.setTitle('Beispielbrief – erfundene Schülerdaten');
        await appendLetter(pdf, exampleStudent(), options!);
        bytes = await pdf.save();
      } else {
        bytes = await exportZip(plans, data.materials, buffers, (done, total) => ctx.postMessage({ id, progress: { done, total } }), options, type === 'letters');
      }
      ctx.postMessage({ id, result: bytes }, [bytes.buffer]);
      return;
    } else throw new Error('Unbekannter Vorgang.');
    ctx.postMessage({ id, result });
  } catch (error) { ctx.postMessage({ id, error: error instanceof Error ? error.message : 'Die Verarbeitung ist fehlgeschlagen.' }); }
};
