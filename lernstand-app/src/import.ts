import * as XLSX from 'xlsx';
import { Unzip, UnzipInflate } from 'fflate';
import { AREAS, LIMITS, classify, type Student, type Area } from './domain';
export function checkWorkbookZip(data: ArrayBuffer): void {
  if (data.byteLength > LIMITS.inputBytes) throw new Error('Die Excel-Datei darf höchstens 5 MB groß sein.');
  const view = new DataView(data);
  let eocd = -1;
  for (let i = data.byteLength - 22; i >= Math.max(0, data.byteLength - 65557); i--) if (view.getUint32(i, true) === 0x06054b50) { eocd = i; break; }
  if (eocd < 0) throw new Error('Keine gültige XLSX-Datei.');
  const count = view.getUint16(eocd + 10, true);
  let offset = view.getUint32(eocd + 16, true), total = 0;
  if (count > 500 || count === 0 || view.getUint16(eocd + 4, true) !== 0) throw new Error('Die XLSX-Datei ist zu komplex oder nicht unterstützt.');
  for (let i = 0; i < count; i++) {
    if (offset + 46 > eocd || view.getUint32(offset, true) !== 0x02014b50) throw new Error('Beschädigte XLSX-Datei.');
    const size = view.getUint32(offset + 24, true);
    total += size;
    if (total > LIMITS.unpackedBytes || (view.getUint16(offset + 8, true) & 1)) throw new Error('Die XLSX-Datei ist zu groß oder verschlüsselt.');
    offset += 46 + view.getUint16(offset + 28, true) + view.getUint16(offset + 30, true) + view.getUint16(offset + 32, true);
  }
  // Check actual inflated bytes as well: ZIP metadata can lie about expanded sizes.
  let inflated = 0, entries = 0;
  const unzip = new Unzip(file => {
    if (++entries > 500) throw new Error('Die XLSX-Datei enthält zu viele Einträge.');
    file.ondata = (error, chunk) => {
      if (error) throw new Error(inflated > LIMITS.unpackedBytes ? 'Die entpackte XLSX-Datei ist zu groß.' : 'Beschädigte XLSX-Datei.');
      inflated += chunk.length;
      if (inflated > LIMITS.unpackedBytes) throw new Error('Die entpackte XLSX-Datei ist zu groß.');
    };
    file.start();
  });
  unzip.register(UnzipInflate);
  const input = new Uint8Array(data);
  for (let i = 0; i < input.length; i += 4096) unzip.push(input.subarray(i, i + 4096), i + 4096 >= input.length);
  if (!entries) throw new Error('Keine gültige XLSX-Datei.');
}
export function parseWorkbook(data: ArrayBuffer): Student[] {
  checkWorkbookZip(data);
  let wb: XLSX.WorkBook;
  try { wb = XLSX.read(data, { type: 'array', cellFormula: true, sheetRows: 105 }); }
  catch { throw new Error('Die XLSX-Datei konnte nicht gelesen werden. Bitte die Vorlage verwenden.'); }
  const ws = wb.Sheets['schriftliches Rechnen'];
  if (!ws) throw new Error('Das Tabellenblatt „schriftliches Rechnen“ fehlt.');
  const text = (cell: string) => String(ws[cell]?.v ?? '').trim();
  const headers: Record<string, string> = { A2: 'Name:', C2: 'Subtraktion', E2: 'Multiplikation', G2: 'Division', J2: 'Aufgaben 13-26', M2: 'Aufgaben 27-40' };
  for (const [cell, expected] of Object.entries(headers)) if (text(cell) !== expected) throw new Error(`Unbekannte Vorlage: In ${cell} wird „${expected}“ erwartet.`);
  const range = XLSX.utils.decode_range(ws['!fullref'] ?? ws['!ref'] ?? 'A1');
  if (range.e.r > 104) throw new Error('Die Vorlage darf höchstens 100 Schülerzeilen enthalten.');
  const students: Student[] = [], errors: string[] = [];
  for (let row = 3; row <= range.e.r + 1; row++) {
    if (['ok', 'Lücken'].includes(text(`C${row}`)) && ws[`D${row}`]?.f?.toUpperCase().includes('COUNTIF')) break;
    const name = text(`A${row}`);
    const raw = AREAS.map(a => ws[`${a.column}${row}`]);
    if (!name && raw.every(cell => !cell || cell.v === '' || cell.v === undefined)) continue;
    if (name.length > 120 || ws[`A${row}`]?.f) { errors.push(`A${row}: Bitte einen Namen als Text mit höchstens 120 Zeichen eintragen.`); continue; }
    const scores = {} as Record<Area, number>, levels = {} as Record<Area, string>;
    let valid = true;
    AREAS.forEach((area, i) => {
      const cell = raw[i], value = cell?.v;
      if (!cell || value === undefined || value === '') { errors.push(`${area.column}${row}: Punktwert fehlt.`); valid = false; return; }
      if (cell.f || typeof value !== 'number' || !Number.isInteger(value) || value < 0 || value > area.max) {
        errors.push(`${area.column}${row}: Ganze Punktzahl zwischen 0 und ${area.max} erforderlich (keine Formel).`); valid = false; return;
      }
      scores[area.id] = value;
      levels[area.id] = classify(area.id, value);
    });
    if (valid) students.push({ id: `row-${row}`, name, scores, levels });
  }
  if (errors.length) throw new Error(errors.slice(0, 12).join('\n') + (errors.length > 12 ? `\n… und ${errors.length - 12} weitere Fehler.` : ''));
  if (!students.length) throw new Error('Keine ausgefüllten Schülerzeilen gefunden. Bitte alle fünf Punktwerte eintragen.');
  if (students.length > LIMITS.students) throw new Error('Höchstens 100 Schüler pro Datei möglich.');
  return students;
}
export function makeTemplate(): ArrayBuffer {
  const wb = XLSX.utils.book_new();
  const rows: (string | number | null)[][] = [
    ['Lernstand 5', null, 'schriftliches Rechnen', null, null, null, null, null, null, 'Operationsverständnis', null, null, 'Zahlverständnis'],
    ['Name:', null, 'Subtraktion', null, 'Multiplikation', null, 'Division', null, null, 'Aufgaben 13-26', null, null, 'Aufgaben 27-40'],
  ];
  for (let i = 0; i < 29; i++) rows.push([]);
  const ws = XLSX.utils.aoa_to_sheet(rows);
  ws['!cols'] = [{ wch: 24 }, { wch: 3 }, ...Array.from({ length: 12 }, () => ({ wch: 20 }))];
  ws['!ref'] = 'A1:N31';
  for (let row = 3; row <= 31; row++) {
    for (const [col, source] of [['D', 'C'], ['F', 'E'], ['H', 'G']]) ws[`${col}${row}`] = { t: 's', f: `IF(${source}${row}="","",IF(${source}${row}<3,"Lücken","ok"))` };
    ws[`K${row}`] = { t: 's', f: `IF(J${row}="","",IF(J${row}<4,"Stufe 1a",IF(J${row}<6,"Stufe 1b",IF(J${row}<11,"Stufe 2","Stufe 3"))))` };
    ws[`N${row}`] = { t: 's', f: `IF(M${row}="","",IF(M${row}<5,"Stufe 1",IF(M${row}<8,"Stufe 2a",IF(M${row}<11,"Stufe 2b","Stufe 3"))))` };
  }
  XLSX.utils.book_append_sheet(wb, ws, 'schriftliches Rechnen');
  return XLSX.write(wb, { type: 'array', bookType: 'xlsx' });
}
