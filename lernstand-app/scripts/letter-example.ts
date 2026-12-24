import { mkdir, readFile, writeFile } from 'node:fs/promises';
import { PDFDocument } from 'pdf-lib';
import { appendLetter } from '../src/letter';
import { exampleStudent } from '../src/letter-example';

const pdf = await PDFDocument.create();
pdf.setTitle('Beispielbrief – erfundene Schülerdaten');
await appendLetter(pdf, exampleStudent(), { fontBytes: new Uint8Array(await readFile(new URL('../src/fonts/DejaVuSans.ttf', import.meta.url))) });
await mkdir(new URL('../public/', import.meta.url), { recursive: true });
await writeFile(new URL('../public/beispielbrief.pdf', import.meta.url), await pdf.save());
console.log('Beispielbrief mit erfundenen Schülerdaten erstellt.');
