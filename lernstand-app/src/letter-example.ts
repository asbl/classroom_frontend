import { AREAS, classify, type Student } from './domain';

// Always synthetic: previews must never pick a child from the uploaded class.
export function exampleStudent(): Student {
  const scores = { subtraktion: 2, multiplikation: 4, division: 1, operationsverstaendnis: 7, zahlenverstaendnis: 8 };
  return { id: 'example', name: 'Alex Beispiel', scores, levels: Object.fromEntries(AREAS.map(area => [area.id, classify(area.id, scores[area.id])])) as Student['levels'] };
}
