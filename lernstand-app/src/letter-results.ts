import { rgb, type PDFPage } from 'pdf-lib';
import { AREAS, classify, type Student } from './domain';
import { operationLevels, numberLevels } from './letter-content';
import { type PdfText } from './pdf-text';

const colors = { red: rgb(.90, .68, .68), blue: rgb(.70, .85, .92), green: rgb(.91, .94, .81) };

/** Ergebnisübersicht nach der letzten Seite des Auswertungsbogens. */
export function drawResults(page: PDFPage, printer: PdfText, student: Student): void {
  let y = 748;
  const ink = rgb(.35, .43, .39);
  const neutral = rgb(.96, .97, .96);
  function row(values: string[], widths: number[], fill = neutral, selected?: number) {
    const lines = values.map((value, i) => printer.wrap(value, 8, widths[i] - 12));
    const height = Math.max(...lines.map(value => value.length), 1) * 10.5 + 8;
    let x = 48;
    values.forEach((_, i) => {
      page.drawRectangle({ x, y: y - height, width: widths[i], height, color: fill, borderColor: ink, borderWidth: .5 });
      lines[i].forEach((line, n) => printer.draw(page, line, x + 6, y - 11 - n * 10.5, 8));
      if (selected === i) {
        const left = x + widths[i] / 2 - 5, bottom = y - height / 2 - 5;
        page.drawRectangle({ x: left, y: bottom, width: 10, height: 10, borderColor: ink, borderWidth: 1 });
        page.drawLine({ start: { x: left + 2, y: bottom + 5 }, end: { x: left + 4, y: bottom + 2 }, thickness: 1.5 });
        page.drawLine({ start: { x: left + 4, y: bottom + 2 }, end: { x: left + 9, y: bottom + 9 }, thickness: 1.5 });
      }
      x += widths[i];
    });
    y -= height;
  }
  function heading(title: string, description: string) {
    printer.draw(page, title, 48, y, 13);
    y -= 10;
    row([description], [499]);
  }
  heading('Rechenverfahren', 'Wie sicher werden die schriftlichen Rechenverfahren angewendet?');
  row(['Das schriftliche Verfahren wird …', ...AREAS.slice(0, 3).map(area => `${area.label}\n${student.scores[area.id]} / ${area.max} Punkte`)], [220, 93, 93, 93]);
  for (const [level, label, fill] of [['ok', 'sicher angewendet.', colors.green], ['Lücken', 'nur teilweise sicher oder unsicher angewendet.', colors.red]] as const) {
    // Jede Verfahrensspalte hat genau eine Markierung.
    const top = y;
    row([label, '', '', ''], [220, 93, 93, 93], fill);
    AREAS.slice(0, 3).forEach((area, index) => {
      if (classify(area.id, student.scores[area.id]) === level) printer.draw(page, '✓', 48 + 220 + index * 93 + 41, (top + y) / 2 - 4, 12);
    });
  }
  y -= 20;
  for (const [area, levels, description] of [
    ['operationsverstaendnis', operationLevels, 'Wie sicher können Situationen (Beschreibungen, Handlungen, Bilder, Texte) und Rechenoperationen einander zugeordnet werden?'],
    ['zahlenverstaendnis', numberLevels, 'Wie sicher gelingt der Umgang mit natürlichen Zahlen in unterschiedlichen Zahldarstellungen?'],
  ] as const) {
    const definition = AREAS.find(item => item.id === area)!;
    const score = student.scores[area];
    heading(`${definition.label} · ${score} / ${definition.max} Punkte`, description);
    row(['Lernstandsstufe und Beschreibung', 'Aufgabenbeispiel mit Lösung', 'Ergebnis\nIhres Kindes'], [213, 211, 75]);
    for (const [level, [meaning, example]] of Object.entries(levels)) {
      const fill = level === 'Stufe 3' ? colors.green : level.startsWith('Stufe 2') ? colors.blue : colors.red;
      row([`${level}\n${meaning}`, example, ''], [213, 211, 75], fill, classify(area, score) === level ? 2 : undefined);
    }
    y -= 20;
  }
  printer.draw(page, 'Markiert ist jeweils das erreichte Ergebnis. Je höher die Stufe, desto besser das Ergebnis.', 48, y + 9, 8);
}
