import { PDFDocument } from 'pdf-lib';
import { createTextCache } from './pdf-text';
import { appendLetter, type LetterOptions } from './letter';
import { zipSync } from 'fflate';
import { LIMITS, sortMaterials, uniqueNames, validatePlan, type Plan, type Material } from './domain';
export async function exportZip(plans: Plan[], materials: Material[], buffers: Map<string, Uint8Array>, progress: (done: number, total: number) => void, letter?: LetterOptions, lettersOnly = false): Promise<Uint8Array> {
  if (!plans.length || plans.length > LIMITS.students) throw new Error('Ungültige Schüleranzahl.');
  const names = uniqueNames(plans.map(p => p.student));
  const files: Record<string, Uint8Array> = Object.create(null);
  const sources = new Map<string, PDFDocument>();
  let totalBytes = 0;
  const textCache = createTextCache();
  for (let i = 0; i < plans.length; i++) {
    const plan = plans[i];
    const error = validatePlan(plan, materials);
    if (error && !lettersOnly) throw new Error(error);
    const pdf = await PDFDocument.create();
    pdf.setTitle(lettersOnly ? 'Lernstand – persönliche Rückmeldung' : letter ? 'Lernstand – Rückmeldung und Fördermaterial' : 'Lernstand – Fördermaterial');
    if (letter) await appendLetter(pdf, plan.student, letter, textCache);
    if (lettersOnly && !letter) throw new Error('Briefkonfiguration fehlt.');
    pdf.setProducer('Lernstand – lokale Verarbeitung');
    pdf.setCreator('Lernstand');
    for (const m of sortMaterials(materials.filter(m => !lettersOnly && plan.selected.includes(m.id)))) {
      if (!sources.has(m.id)) {
        const data = buffers.get(m.id);
        if (!data) throw new Error(`Material fehlt: ${m.name}`);
        try { sources.set(m.id, await PDFDocument.load(data)); }
        catch { throw new Error(`Material-PDF nicht lesbar: ${m.name}`); }
      }
      const source = sources.get(m.id)!;
      for (const page of await pdf.copyPages(source, source.getPageIndices())) pdf.addPage(page);
    }
    files[names[i]] = await pdf.save();
    totalBytes += files[names[i]].length;
    if (totalBytes > LIMITS.outputBytes) throw new Error('Das Paket überschreitet 200 MB. Bitte weniger Material wählen oder die Klasse aufteilen.');
    progress(i + 1, plans.length);
  }
  return zipSync(files, { level: 0 });
}
