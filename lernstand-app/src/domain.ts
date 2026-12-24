export const AREAS = [
  { id: 'subtraktion', label: 'Subtraktion', column: 'C', max: 4, levels: ['Lücken', 'ok'] },
  { id: 'multiplikation', label: 'Multiplikation', column: 'E', max: 4, levels: ['Lücken', 'ok'] },
  { id: 'division', label: 'Division', column: 'G', max: 4, levels: ['Lücken', 'ok'] },
  { id: 'operationsverstaendnis', label: 'Operationsverständnis', column: 'J', max: 14, levels: ['Stufe 1a', 'Stufe 1b', 'Stufe 2', 'Stufe 3'] },
  { id: 'zahlenverstaendnis', label: 'Zahlverständnis', column: 'M', max: 14, levels: ['Stufe 1', 'Stufe 2a', 'Stufe 2b', 'Stufe 3'] },
] as const;
export type Area = typeof AREAS[number]['id'];
export interface Student { id: string; name: string; kuerzel?: string; scores: Record<Area, number>; levels: Record<Area, string> }
export interface Material { id: string; area: Area; level: string; name: string; pages: number; url?: string }
export interface Catalog { materialUpdatedAt?: string | null; materials: Material[]; issues: string[] }
export interface Plan { student: Student; selected: string[]; error?: string }
export type Mode = 'all' | 'count' | 'pages' | 'individual';
export const LIMITS = { inputBytes: 5 * 1024 * 1024, unpackedBytes: 30 * 1024 * 1024, students: 100, materialBytes: 80 * 1024 * 1024, materialCount: 150, pagesPerPdf: 100, pageTarget: 300, outputBytes: 200 * 1024 * 1024 };
export function classify(area: Area, score: number): string {
  if (area === 'operationsverstaendnis') return score < 4 ? 'Stufe 1a' : score < 6 ? 'Stufe 1b' : score < 11 ? 'Stufe 2' : 'Stufe 3';
  if (area === 'zahlenverstaendnis') return score < 5 ? 'Stufe 1' : score < 8 ? 'Stufe 2a' : score < 11 ? 'Stufe 2b' : 'Stufe 3';
  return score < 3 ? 'Lücken' : 'ok';
}
const collator = new Intl.Collator('de', { numeric: true });
export function sortMaterials(items: Material[]): Material[] {
  return [...items].sort((a, b) => AREAS.findIndex(x => x.id === a.area) - AREAS.findIndex(x => x.id === b.area) || collator.compare(a.name, b.name) || a.id.localeCompare(b.id));
}
export function missingMaterials(materials: Material[]): string[] {
  return AREAS.flatMap(a => a.levels.filter(level => !materials.some(m => m.area === a.id && m.level === level)).map(level => `Material fehlt: ${a.label} / ${level}`));
}
export function materialFolder(level: string): string {
  return level === 'Lücken' ? 'Stufe1' : level === 'ok' ? 'Stufe2' : level;
}
export function isSolutionPath(path: string): boolean {
  return /-l(?:oe|ö)sung\.pdf$/i.test(path.normalize('NFC'));
}
export function parseMaterialPath(path: string): { area: Area; level: string; name: string } | undefined {
  const parts = path.normalize('NFC').split('/');
  if (parts.length !== 3 || parts.some(p => p === '..' || p === '.')) return;
  const area = AREAS.find(a => a.id === parts[0]);
  const level = area?.levels.find(level => materialFolder(level) === parts[1]);
  if (!area || !level || !/\.pdf$/i.test(parts[2])) return;
  return { area: area.id, level, name: parts[2] };
}
export function availableFor(student: Student, materials: Material[]): Material[] {
  return sortMaterials(materials.filter(m => m.level === student.levels[m.area]));
}
export function filename(name: string): string {
  const base = name.toLowerCase().replace(/ä/g, 'ae').replace(/ö/g, 'oe').replace(/ü/g, 'ue').replace(/ß/g, 'ss').normalize('NFKD').replace(/[\u0300-\u036f]/g, '').replace(/[^a-z0-9]+/g, '_').replace(/^_+|_+$/g, '').slice(0, 80).replace(/_+$/g, '') || 'schueler';
  return /^(con|prn|aux|nul|com[0-9]|lpt[0-9])$/.test(base) ? `schueler_${base}` : base;
}
/** Bezeichnung für Oberfläche und Dateiname; der Name selbst ist freiwillig. */
export function label(student: Student): string {
  return student.name || student.kuerzel || `Zeile ${student.id.replace(/^row-/, '')}`;
}
export function uniqueNames(students: Student[]): string[] {
  const used = new Set<string>();
  return students.map(s => { const base = filename(label(s)); let value = base; let n = 2; while (used.has(value)) value = `${base}_${n++}`; used.add(value); return `${value}.pdf`; });
}
// Exact subset-sum per area, then combination across areas. One or more PDFs per area.
// Retaining all area page distributions per total is unnecessary: variance cost is additive
// for a fixed grand total (sum of squared area totals), so dynamic programming stays bounded.
export function closestPages(items: Material[], target: number): string[] {
  if (!Number.isInteger(target) || target < 1 || target > LIMITS.pageTarget) throw new Error('Ungültiges Seitenziel.');
  items = sortMaterials(items);
  const ranks = new Map(items.map((m, i) => [m.id, i]));
  const earlier = (a: string[], b: string[]) => {
    for (let i = 0; i < Math.min(a.length, b.length); i++) { const delta = ranks.get(a[i])! - ranks.get(b[i])!; if (delta) return delta < 0; }
    return a.length < b.length;
  };
  const largest = Math.max(1, ...items.map(m => m.pages));
  const cap = Math.max(target + largest, AREAS.length * largest);
  let combined = new Map<number, { ids: string[]; cost: number }>([[0, { ids: [], cost: 0 }]]);
  for (const area of AREAS) {
    const options = new Map<number, string[]>([[0, []]]);
    for (const m of items.filter(m => m.area === area.id)) {
      for (const [sum, ids] of [...options]) {
        const next = sum + m.pages;
        const candidate = [...ids, m.id];
        if (next <= cap && (!options.has(next) || earlier(candidate, options.get(next)!))) options.set(next, candidate);
      }
    }
    options.delete(0);
    const next = new Map<number, { ids: string[]; cost: number }>();
    for (const [sum, current] of combined) for (const [pages, ids] of options) {
      const total = sum + pages;
      if (total > cap) continue;
      const cost = current.cost + pages * pages;
      const candidate = [...current.ids, ...ids];
      const existing = next.get(total);
      if (!existing || cost < existing.cost || (cost === existing.cost && earlier(candidate, existing.ids))) next.set(total, { ids: candidate, cost });
    }
    combined = next;
  }
  const best = [...combined.keys()].sort((a, b) => Math.abs(a - target) - Math.abs(b - target) || a - b)[0];
  if (best === undefined) throw new Error('Mindestens ein Material pro Bereich ist erforderlich.');
  return combined.get(best)!.ids;
}
export function createPlans(students: Student[], materials: Material[], mode: Mode, counts: Record<Area, number>, target: number): Plan[] {
  return students.map(student => {
    const items = availableFor(student, materials);
    const missing = AREAS.filter(a => !items.some(m => m.area === a.id));
    if (missing.length) return { student, selected: items.map(m => m.id), error: `Material fehlt: ${missing.map(a => `${a.label} / ${student.levels[a.id]}`).join(', ')}` };
    if (mode === 'pages') return { student, selected: closestPages(items, target) };
    if (mode === 'count') {
      const invalid = AREAS.find(a => !Number.isInteger(counts[a.id]) || counts[a.id] < 1 || items.filter(m => m.area === a.id).length < counts[a.id]);
      if (invalid) return { student, selected: [], error: `Nicht genügend PDFs: ${invalid.label}` };
      return { student, selected: AREAS.flatMap(a => items.filter(m => m.area === a.id).slice(0, counts[a.id]).map(m => m.id)) };
    }
    return { student, selected: items.map(m => m.id) };
  });
}
export function validatePlan(plan: Plan, materials: Material[]): string | undefined {
  const available = availableFor(plan.student, materials);
  if (new Set(plan.selected).size !== plan.selected.length || plan.selected.some(id => !available.some(m => m.id === id))) return 'Ungültige Materialauswahl.';
  const missing = AREAS.filter(a => !available.some(m => m.area === a.id && plan.selected.includes(m.id)));
  return missing.length ? `Mindestens eine PDF auswählen: ${missing.map(a => a.label).join(', ')}` : undefined;
}
