import type { Blueprint, ExamAnswer, ExamResult, PracticeTask } from '#lib/api/models.ts';

export function blueprint(extra: Partial<Blueprint> = {}): Blueprint {
  return {
    status: 'ready',
    error: null,
    waiting_reason: null,
    duration_minutes: 120,
    total_points: 40,
    estimated_criteria: false,
    tasks: [
      { key: 'a', title: 'Fehlertext', points: 10, kind: 'error_text', alternatives: [{ key: 'a', title: 'Fehlertext' }] },
      {
        key: 'b', title: 'Bericht oder Stellungnahme', points: 30, kind: 'written',
        alternatives: [{ key: 'b1', title: 'Bericht' }, { key: 'b2', title: 'Stellungnahme' }]
      }
    ],
    ...extra
  };
}

export function writtenTask(extra: Partial<PracticeTask> = {}): PracticeTask {
  return {
    id: 7,
    subject_id: 1,
    task_key: 'b',
    title: 'Bericht oder Stellungnahme',
    kind: 'written',
    source: 'generated',
    points: 30,
    suggested_minutes: 60,
    intro: 'Wähle die Form, die die Aufgabe verlangt.',
    instructions: 'Schreibe einen sachlichen Bericht über das Sommerfest des Gartenvereins.',
    material: 'Am Samstag feierte der Gartenverein Lindenhof sein Sommerfest.\n\nGegen 15 Uhr fiel der Strom am Kuchenstand aus.',
    lines: null,
    criteria: [{ criterion: 'Sachlichkeit', points: 10 }, { criterion: 'Aufbau', points: 20 }],
    alternative: { key: 'b1', title: 'Bericht' },
    ...extra
  };
}

export function errorTask(extra: Partial<PracticeTask> = {}): PracticeTask {
  return writtenTask({
    id: 8,
    task_key: 'a',
    title: 'Fehlertext',
    kind: 'error_text',
    source: 'sample',
    points: 10,
    suggested_minutes: 20,
    intro: '',
    instructions: 'Berichtige die Fehler im Text.',
    material: '',
    lines: [
      { text: 'Der Verein hatte vieleicht zu wenig Stühle.', errors: 1 },
      { text: 'Alle Gäste waren zufrieden.', errors: 0 }
    ],
    criteria: [{ criterion: 'Fehler gefunden', points: 10 }],
    alternative: { key: 'a', title: 'Fehlertext' },
    ...extra
  });
}

export function result(extra: Partial<ExamResult> = {}): ExamResult {
  return {
    criteria: [
      { criterion: 'Sachlichkeit', max: 10, awarded: 7.5, comment: 'Eine Wertung im zweiten Absatz.' },
      { criterion: 'Aufbau', max: 20, awarded: 15, comment: 'Die Reihenfolge stimmt.' }
    ],
    points: 22.5,
    max_points: 30,
    marked_errors: [{ quote: 'leider total chaotisch', correction: 'ungeplant', kind: 'expression' }],
    transcript: null,
    feedback: 'Solider Bericht, achte auf neutrale Wörter.',
    known_errors: null,
    ...extra
  };
}

export function answer(extra: Partial<ExamAnswer> = {}): ExamAnswer {
  return {
    id: 50,
    task_id: 7,
    practice_exam_id: null,
    status: 'submitted',
    error: null,
    waiting_reason: null,
    text: 'Am Samstag fand das Sommerfest statt.',
    lines: null,
    pages: 0,
    created_at: '2026-12-01T10:00:00Z',
    graded_at: null,
    result: null,
    expected: null,
    ...extra
  };
}
