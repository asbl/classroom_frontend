// Erfundenes Material für die Browser-Tests. Im Betrieb liefert Classroom Katalog, Blätter und Gesamt-ZIP.
import { mkdir, rm, writeFile } from 'node:fs/promises';
import path from 'node:path';
import { PDFDocument } from 'pdf-lib';
import { zipSync } from 'fflate';
import { AREAS, materialFolder } from '../src/domain';

const archive: Record<string, Uint8Array> = {};
await rm('.e2e-material', { recursive: true, force: true });
for (const area of AREAS) for (const level of area.levels) for (const name of ['ab-1.pdf', 'ab-1-loesung.pdf']) {
  const file = `${area.id}/${materialFolder(level)}/${name}`;
  const pdf = await PDFDocument.create();
  pdf.addPage().drawText(`Synthetic test: ${file}`);
  const data = await pdf.save();
  archive[`foerdermaterial/${file}`] = data;
  await mkdir(path.dirname(`.e2e-material/${file}`), { recursive: true });
  await writeFile(`.e2e-material/${file}`, data);
}
// Der Server-Katalog bleibt leer: die Tests laden ihr Material als lokalen Ordner.
await writeFile('dist/catalog.json', JSON.stringify({ materialUpdatedAt: null, materials: [], issues: [] }));
await writeFile('dist/foerdermaterial-komplett.zip', zipSync(archive));
