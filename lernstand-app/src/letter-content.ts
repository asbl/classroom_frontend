import { classify, type Area, type Student } from './domain';
export function validateMoodleUrl(value = ''): string {
  const url = value.trim();
  if (!url) return '';
  try { const parsed = new URL(url); if (['https:', 'http:'].includes(parsed.protocol) && !parsed.username && !parsed.password && url.length <= 500) return parsed.href; } catch {}
  throw new Error('Bitte eine vollständige Moodle-URL mit https:// oder http:// eingeben (höchstens 500 Zeichen).');
}
export function resultColor(area: Area, score: number): 'red' | 'blue' | 'green' {
  const level = classify(area, score);
  return level === 'ok' || level === 'Stufe 3' ? 'green' : level.startsWith('Stufe 2') ? 'blue' : 'red';
}
// Grundlage: Mathematik_Auswertungsbogen.pdf, letzte Seite.
// Lösungen erläutern die Aufgabenbeispiele; sie sind keine weiteren Testergebnisse.
export const operationLevels: Record<string, [string, string]> = {
  'Stufe 3': ['Operationen bei komplexen und problemhaltigen Situationen verstehen und flexibel anwenden.', 'Lena und Sonja haben zusammen 40 CDs. Sonja hat 6 mehr. Wie viele hat Lena? Lösung: (40 − 6) : 2 = 17.'],
  'Stufe 2': ['Verknüpfte bzw. mehrschrittige Operationen verstehen.', 'Timo baut 10 Türme mit je 8 Bauklötzen. Er hat 62 Klötze. Wie viele fehlen? Lösung: 10 · 8 − 62 = 18.'],
  'Stufe 1b': ['Elementare Operationen verstehen.', 'Ralf hat 37 Euro gespart. Ein Skateboard kostet 69 Euro. Wie viel fehlt? Lösung: 69 − 37 = 32 Euro.'],
  'Stufe 1a': ['Einfachste Operationen bei klar strukturierten Situationen verstehen.', 'Luca hat 8 Bonbons und gibt 3 ab. Wie viele bleiben? Lösung: 8 − 3 = 5 Bonbons.'],
};
export const numberLevels: Record<string, [string, string]> = {
  'Stufe 3': ['Zahlen bei komplexen und problemhaltigen Situationen verstehen und flexibel mit Zahlen umgehen.', 'Lege 10 Plättchen in die Stellenwerttafel (HT bis E). Die kleinste sechsstellige Zahl ist 100 009: 1 HT und 9 E.'],
  'Stufe 2b': ['Komplexe Beziehungen zwischen Stellenwerten berücksichtigen und Vorstellungen zu Zahlgrößen nutzen.', 'Verschiebe bei 9 999 ein Plättchen von Z nach H: Es entsteht 10 089. Die Zahl wird um 100 − 10 = 90 größer.'],
  'Stufe 2a': ['Beziehungen zwischen Stellenwerten erkennen und nutzen.', 'Zähle von 62 190 in Tausenderschritten rückwärts. Die nächsten drei Zahlen: 61 190, 60 190, 59 190.'],
  'Stufe 1': ['Mit einzelnen Stellenwerten umgehen.', 'Stelle 352 mit einem Modell dar: 3 Hunderterplatten, 5 Zehnerstangen und 2 Einerwürfel; also 3 Hunderter + 5 Zehner + 2 Einer.'],
};
export function levelMeaning(area: Area, score: number): string {
  const level = classify(area, score);
  if (area === 'operationsverstaendnis') return operationLevels[level][0];
  if (area === 'zahlenverstaendnis') return numberLevels[level][0];
  return level === 'ok' ? 'Das schriftliche Rechenverfahren wurde sicher angewendet.' : 'Das schriftliche Rechenverfahren wurde nur teilweise sicher oder unsicher angewendet.';
}
export function levelExample(area: Area, score: number): string {
  if (area === 'operationsverstaendnis') return operationLevels[classify(area, score)][1];
  if (area === 'zahlenverstaendnis') return numberLevels[classify(area, score)][1];
  return {
    subtraktion: 'Beispiel zum Verfahren: 403 − 178 = 225. Beim Entbündeln entstehen aus 1 Hunderter 10 Zehner; aus 1 Zehner werden 10 Einer.',
    multiplikation: 'Beispiel zum Verfahren: 24 · 13 = 24 · 10 + 24 · 3 = 240 + 72 = 312. Die Teilprodukte stehen passend zu ihren Stellenwerten.',
    division: 'Beispiel zum Verfahren: 156 : 3 = 52. 15 Zehner geteilt durch 3 sind 5 Zehner; 6 Einer geteilt durch 3 sind 2 Einer.',
  }[area];
}
export function recommendations(student: Student): string[] {
  const items: string[] = [];
  if (student.scores.zahlenverstaendnis <= 7) items.push('Zahlverständnis (N1, N2): Stellenwerte darstellen, bündeln, am Zahlenstrahl ordnen und vergleichen.');
  else items.push('Zahlverständnis vertiefen (N1, N2): Zahlen zerlegen und Veränderungen begründen.');
  items.push(student.scores.operationsverstaendnis <= 5
    ? 'Operationsverständnis (N3, N4): zu Situationen, Bildern und Handlungen passende Rechnungen finden.'
    : 'Operationsverständnis vertiefen (N3, N4): Rechengeschichten erfinden, Rechenschritte begründen.');
  if (student.scores.subtraktion < 3) items.push('Subtraktion (N7B): schriftliches Verfahren verstehen; bei Unsicherheit zuerst Plus/Minus mit N3, N5 üben.');
  if (student.scores.multiplikation < 3 || student.scores.division < 3) items.push('Multiplikation/Division (N4, N6): Gruppen und Aufteilen verstehen, dann schriftliches Verfahren üben (N8).');
  return items;
}
export const LITERATURE = [
  'Ergänzend, freiwillig: „Mathe sicher können“ – Natürliche Zahlen (Cornelsen, ISBN 978-3-06-007511-9) und Sachrechnen-Förderheft (ISBN 978-3-06-001035-6).',
];
export const DZLM_LINK = 'https://mathe-sicher-koennen.dzlm.de/material-sek/natuerliche-zahlen';
// Geprüft am 17.09.2026: alle Links liefern HTTP 200 mit application/pdf.
export const MODULE_LINKS: Record<string, string> = {
  N1: 'https://mathe-sicher-koennen.dzlm.de/mskfiles/uploads/Dokumente/msk_df_n1ab-stellenwerte_250708_auflage2.pdf',
  N2: 'https://mathe-sicher-koennen.dzlm.de/mskfiles/uploads/Dokumente/msk_df_n2abc_zahlenstrahl_260711_auflage2.pdf',
  N3: 'https://mathe-sicher-koennen.dzlm.de/mskfiles/uploads/Dokumente/msk_df_n3-addition_und_subtraktion_verstehen_250424_auflage2.pdf',
  N4: 'https://mathe-sicher-koennen.dzlm.de/mskfiles/uploads/Dokumente/msk_df_n4ab-multiplikation-division-verstehen_260202.pdf',
  N5: 'https://mathe-sicher-koennen.dzlm.de/mskfiles/uploads/Dokumente/msk_df_n5a-addieren_und_subtrahieren_250513_auflage2.pdf',
  N6: 'https://mathe-sicher-koennen.dzlm.de/mskfiles/uploads/Dokumente/msk_df_n6abc-multiplizieren-dividieren_250513_auflage2.pdf',
  N7B: 'https://mathe-sicher-koennen.dzlm.de/mskfiles/uploads/Dokumente/msk_df_n7ab-schriftlich_addieren_und_subtrahieren_250513_auflage2.pdf',
  N8: 'https://mathe-sicher-koennen.dzlm.de/mskfiles/uploads/Dokumente/msk_df_n8a_schriftlich_multiplizieren_dividieren_250513_auflage2.pdf',
};

export const LETTER_FIELDS = [
  { key: 'literature', label: 'Hefte und ergänzende Literatur', value: LITERATURE.join('\n\n') },
  {
    "key": "title",
    "label": "Überschrift",
    "value": "Lernstand 5 · Mathematik"
  },
  {
    "key": "greeting",
    "label": "Anrede",
    "value": "Liebe Eltern und Erziehungsberechtigte, liebe/r {name},"
  },
  {
    "key": "introduction",
    "label": "Einleitung",
    "value": "mit diesem Brief erhalten Sie die Ergebnisse von {name} bei Lernstand 5 – Mathematik. Die Erhebung zeigt zu Schulbeginn ausgewählte mathematische Basiskompetenzen und dient der Mathematiklehrkraft als Ansatzpunkt für gezielte Förderung an der weiterführenden Schule."
  },
  {
    "key": "context",
    "label": "Einordnung der Diagnose",
    "value": "Bitte nehmen Sie die Ergebnisse ernst, ohne sie zu überbewerten: Sie sind keine Schulnoten, fließen nicht in die Fachnote ein und erlauben keine Aussage zur Schulart. Wiederholung und gezielte Förderung können die Kompetenzen zu Schuljahresbeginn gut festigen.\n\nAuf der nächsten Seite finden Sie die Ergebnisse zu Rechenverfahren, Operationsverständnis und Zahlverständnis; markiert ist jeweils das Ergebnis Ihres Kindes. Je höher die Lernstandsstufe, desto besser das Ergebnis."
  },
  {
    "key": "moodle",
    "label": "Hinweis zum Moodle-Kurs",
    "value": "Im Moodle-Kurs findest du weitere Materialien zum Üben – beginne mit den passenden Themen."
  },
  {
    "key": "printedMaterial",
    "label": "Hinweis zu ausgeteiltem Übungsmaterial",
    "value": "Du hast passendes Übungsmaterial in Papierform erhalten, mit Hilfe von künstlicher Intelligenz (KI) gezielt zu deinem Lernstand erstellt. Bearbeite es in kleinen Schritten und erkläre deine Lösungswege."
  },
  {
    "key": "recommendationsIntro",
    "label": "Einleitung zu den Übungen",
    "value": "„Mathe sicher können“ ist ein Förderprogramm, das Grundlagenlücken gezielt aufarbeitet – mit Diagnoseaufgaben und passendem Übungsmaterial zu jedem Baustein. Diese Bausteine passen zu deiner Rückmeldung: beginne mit einem Thema und arbeite es gründlich auf. Kostenlose Bausteine N1–N8:"
  },
  {
    "key": "practice",
    "label": "Hinweise zum Üben",
    "value": "Starte bei einer unsicheren Aufgabe mit einem Modell (Würfel, Stellenwerttafel, Zahlenstrahl oder Skizze) und erkläre, wie es zur Rechnung passt; rechne danach ohne Modell. Bei einem Fehler: den ersten unklaren Schritt erneut darstellen und eine ähnliche Aufgabe üben. Kurze Einheiten von 10–15 Minuten, nach einigen Tagen wiederholt, sowie regelmäßiges Kopfrechnen festigen die Grundlagen am besten."
  },
  {
    "key": "parents",
    "label": "Hinweise für Eltern",
    "value": "Liebe Eltern: Lassen Sie Ihr Kind zunächst selbst denken und erklären, ohne Lösung oder Rechentrick vorzugeben. Fragen wie „Was bedeutet diese Zahl?“ oder „Kannst du das zeichnen?“ helfen. Nutzen Sie bei Unsicherheit kleinere Zahlen und Alltagsmaterial, loben Sie nachvollziehbare Erklärungen statt Tempo und beenden Sie die Einheit bei Überforderung."
  },
  {
    "key": "subtractionInsight",
    "label": "Beispiel Subtraktion: mehr als das Verfahren",
    "value": "Am Beispiel der Subtraktion: Sicher rechnen ist mehr als das schriftliche Verfahren. Dazu gehören Zahlverständnis (Stellenwerte, Zahlbeziehungen), Operationsverständnis (abziehen, ergänzen oder vergleichen erkennen) und Rechenstrategien wie schrittweises Rechnen oder Ergänzen zum nächsten Zehner. Üben lässt sich das durch regelmäßiges Kopfrechnen, eigene Rechenwege bei Sachaufgaben und die Kontrolle des Ergebnisses mit der Umkehraufgabe (Addition)."
  },
  {
    "key": "encouragement",
    "label": "Ermutigung",
    "value": "Du musst nicht alles sofort können. Schritt für Schritt kannst du deine Grundlagen stärken!"
  },
  {
    "key": "closing",
    "label": "Grußformel",
    "value": "Mit freundlichen Grüßen\nDeine Mathematiklehrkraft"
  }
] as const;
export type LetterTextKey = typeof LETTER_FIELDS[number]["key"];
export type LetterTexts = Record<LetterTextKey, string>;
export const DEFAULT_LETTER_TEXTS = Object.fromEntries(LETTER_FIELDS.map(field => [field.key, field.value])) as LetterTexts;
export function resolveLetterTexts(overrides: Partial<LetterTexts> = {}): LetterTexts {
  const result = { ...DEFAULT_LETTER_TEXTS };
  for (const field of LETTER_FIELDS) {
    const value = overrides[field.key] ?? field.value;
    if (typeof value !== "string" || value.length > 5000) throw new Error(`„${field.label}“ darf höchstens 5000 Zeichen enthalten.`);
    result[field.key] = value;
  }
  return result;
}
