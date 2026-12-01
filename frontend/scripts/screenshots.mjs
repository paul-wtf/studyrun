// Captures every page of a build against fixture data, at desk and phone width, in each theme
// the build knows. Playwright is not a dependency; point NODE_PATH at a node_modules that has it,
// and have its Chromium installed (npx playwright install chromium):
//
//   pnpm build
//   NODE_PATH=<dir containing the playwright package> node scripts/screenshots.mjs build /tmp/shots
//
// Without a Playwright-managed Chromium, set CHROMIUM_PATH to a Chromium binary to launch instead
// (it needs system fonts, or FONTCONFIG_FILE pointing at some, or no text renders). ONLY=a,b limits
// the run to the named scenarios.
import { createReadStream, existsSync, mkdirSync, readFileSync, statSync } from 'node:fs';
import { createServer } from 'node:http';
import { createRequire } from 'node:module';
import { extname, join, resolve } from 'node:path';

const { chromium } = createRequire(import.meta.url)('playwright');

const [buildArg, outArg] = process.argv.slice(2);
if (!buildArg || !outArg) {
  console.error('usage: node scripts/screenshots.mjs <buildDir> <outDir>');
  process.exit(2);
}
const buildDir = resolve(buildArg);
const outDir = resolve(outArg);
mkdirSync(outDir, { recursive: true });

const VIEWPORTS = { desktop: { width: 1280, height: 800 }, phone: { width: 360, height: 780 } };
const themed = readFileSync(join(buildDir, 'index.html'), 'utf8').includes('studyrun-theme');
const THEMES = themed ? ['mocha', 'latte'] : [null];

const source = '/api/booklets/1/pdf#page=12';

const modules = [
  {
    id: 1,
    name: 'Betriebswirtschaftslehre',
    position: 0,
    subject_id: 1,
    booklets: [
      { id: 1, filename: 'BWL-Grundlagen.pdf', page_count: 84, status: 'ready', chapters: { pending: 1, generating: 1, verifying: 0, ready: 3, failed: 1, skipped: 0 } },
      { id: 2, filename: 'Kostenrechnung.pdf', page_count: 56, status: 'processing', chapters: { pending: 0, generating: 0, verifying: 0, ready: 0, failed: 0, skipped: 0 } }
    ]
  },
  { id: 2, name: 'Statistik', position: 1, subject_id: 2, booklets: [{ id: 3, filename: 'Deskriptive-Statistik.pdf', page_count: 40, status: 'ready', chapters: { pending: 0, generating: 0, verifying: 0, ready: 4, failed: 0, skipped: 0 } }] },
  { id: 3, name: 'Wirtschaftsrecht', position: 2, subject_id: null, booklets: [] }
];

const chapters = [
  { id: 11, booklet_id: 1, index: 0, title: 'Grundbegriffe der BWL', first_page: 1, last_page: 14, status: 'ready', error: null, waiting_reason: null, active_items: 18 },
  { id: 12, booklet_id: 1, index: 1, title: 'Unternehmensziele', first_page: 15, last_page: 28, status: 'generating', error: null, waiting_reason: null, active_items: 0 },
  { id: 13, booklet_id: 1, index: 2, title: 'Rechtsformen', first_page: 29, last_page: 44, status: 'failed', error: 'Die Prüfung hat zu viele Fragen verworfen.', waiting_reason: null, active_items: 0 },
  { id: 14, booklet_id: 1, index: 3, title: 'Standortwahl', first_page: 45, last_page: 60, status: 'pending', error: null, waiting_reason: 'Wartet auf das Tagesbudget für die Erzeugung.', active_items: 0 },
  { id: 15, booklet_id: 1, index: 4, title: 'Organisation', first_page: 61, last_page: 84, status: 'skipped', error: null, waiting_reason: null, active_items: 0 }
];

const costs = {
  today: { total: 0.97, by_feature: { generate: 0.18, verify: 0.06, grade: 0.15, tutor: 0.03, exam_build: 0.21, exam: 0.34 } },
  month: { total: 10.6, by_feature: { generate: 4.1, verify: 1.2, grade: 2.3, tutor: 0.3, exam_build: 1.4, exam: 1.3 } },
  cap_today: 1,
  remaining_today: 0.82,
  generation_budget_today: 0.5,
  generation_remaining_today: 0.05,
  exam_budget_today: 2,
  exam_remaining_today: 1.66
};

const flags = [
  {
    id: 31, kind: 'mc', source_page: 18, reason: 'wrong', chapter_title: 'Grundbegriffe der BWL', source,
    payload: { prompt: 'Welcher Produktionsfaktor zählt zu den dispositiven Faktoren?', options: ['Werkstoffe', 'Betriebsmittel', 'Planung', 'Ausführende Arbeit'], answer_index: 2, explanation: 'Planung, Organisation und Kontrolle sind dispositive Faktoren.' }
  },
  {
    id: 32, kind: 'true_false', source_page: 22, reason: null, chapter_title: 'Grundbegriffe der BWL', source,
    payload: { statement: 'Das ökonomische Prinzip verlangt immer den maximalen Gewinn.', correct: false, explanation: 'Es verlangt Maximal- oder Minimalprinzip, nicht Gewinnmaximierung.' }
  }
];

const intro = {
  n: 0, type: 'intro', done: false, grading_unavailable: false,
  chapter: {
    id: 11, title: 'Grundbegriffe der BWL', source,
    summary: 'Das Kapitel klärt, womit sich die Betriebswirtschaftslehre beschäftigt und wie Betriebe Güter und Dienstleistungen erstellen.',
    concepts: [
      { term: 'Betrieb', explanation: 'planvoll organisierte Wirtschaftseinheit, die Güter erstellt' },
      { term: 'Ökonomisches Prinzip', explanation: 'mit gegebenen Mitteln den größten Erfolg erzielen, oder einen Erfolg mit den geringsten Mitteln' }
    ]
  }
};
const item = (n, view, extra = {}) => ({ n, type: 'item', done: false, grading_unavailable: false, model_answer: null, item: { source, ...view }, ...extra });
const mc = (n) => item(n, { id: 21, kind: 'mc', prompt: 'Welcher Produktionsfaktor zählt zu den dispositiven Faktoren?', options: ['Werkstoffe', 'Betriebsmittel', 'Planung', 'Ausführende Arbeit'] });
const tf = (n) => item(n, { id: 22, kind: 'true_false', statement: 'Das Minimalprinzip strebt ein festes Ergebnis mit möglichst geringem Mitteleinsatz an.' });
const cloze = (n) => item(n, { id: 24, kind: 'cloze', text: 'Das ___ strebt ein festes Ergebnis mit möglichst geringem Mitteleinsatz an.' });
const free = (n) =>
  item(n, { id: 23, kind: 'free', prompt: 'Erkläre den Unterschied zwischen Effektivität und Effizienz.' }, {
    grading_unavailable: true,
    model_answer: 'Effektivität fragt, ob ein Ziel erreicht wird. Effizienz fragt, wie günstig das Verhältnis von Ergebnis zu Aufwand ist.'
  });
const run = (...entries) => ({ id: 5, entries });
const done = (e) => ({ ...e, done: true });

const mcResult = (correct) => ({
  correct,
  expected: 'Planung',
  explanation: 'Planung, Organisation und Kontrolle sind dispositive Faktoren; Werkstoffe und Betriebsmittel sind Elementarfaktoren.'
});

const tfResult = (correct) => ({ correct, expected: 'Wahr', explanation: 'Beim Minimalprinzip ist das Ergebnis fest und der Einsatz wird minimiert.' });
const clozeResult = (correct) => ({ correct, expected: 'Minimalprinzip', explanation: 'Das Maximalprinzip hält dagegen den Einsatz fest.' });

const json = (body, status = 200) => ({ status, body });

// The browser clock is pinned to this day, and the plan fixtures are dated around it.
const TODAY = new Date('2026-11-24T10:00:00+01:00');

const attempt = (id, sitting, status) => ({ id, sitting, status });
const subject = (id, name, extra) => ({
  id, name, duration_minutes: 90, earliest_semester: '3a', recommended_semester: 3, not_before: null, pass_mark: 50,
  module_ids: [], attempts: [], introduced_share: 0, unlocked: false, expected_booklets: null, effective_expected_booklets: 3, ...extra
});
const subjects = [
  subject(1, 'Kosten- und Leistungsrechnung', { sittings: ['2026-12-20', '2027-03-21'], module_ids: [1], introduced_share: 0.86, unlocked: true }),
  subject(2, 'Statistik', { duration_minutes: 120, sittings: ['2026-12-20', '2027-02-14', '2027-05-16'], module_ids: [2], introduced_share: 0.4, attempts: [attempt(21, '2027-02-14', 'registered')] }),
  subject(3, 'Personalwirtschaft', { recommended_semester: 4, sittings: ['2027-01-17', '2027-03-21'], attempts: [attempt(31, '2027-03-21', 'planned')], expected_booklets: 5, effective_expected_booklets: 5 }),
  subject(4, 'Wirtschaftsrecht', { sittings: ['2027-01-17', '2027-04-18'] }),
  subject(5, 'Marketing', { earliest_semester: '6a', recommended_semester: 6, sittings: ['2027-01-17', '2027-05-16'] }),
  subject(6, 'Grundlagen der BWL', { sittings: ['2026-06-14', '2026-11-15', '2027-02-14'], attempts: [attempt(62, '2026-06-14', 'planned'), attempt(61, '2026-11-15', 'registered')] }),
  subject(7, 'Wirtschaftsmathematik', { sittings: ['2026-10-11', '2027-01-17'], attempts: [attempt(71, '2026-06-14', 'failed'), attempt(72, '2026-10-11', 'passed')] })
];
const semesters = [
  { label: '3a', starts_on: '2026-04-01' },
  { label: '3b', starts_on: '2026-10-01' },
  { label: '4a', starts_on: '2027-04-01' }
];
const entry = (s, state, extra = {}) => ({
  subject_id: s.id, subject_name: s.name, state, sitting: null, register_by: null, feasible: true, study_from: null, study_until: null,
  estimated: false, effort_items: 320, assumed_sitting: false, has_items: true, ...extra
});
const fit = (extra = {}) => ({
  fits: true, course_end: '2028-09-30', missing: [], late_attempts: [], study_minutes_per_week: 360, needed_minutes_per_week: null, needed_pace_per_day: null, uses_measured_pace: false, ...extra
});
const plan = {
  entries: [
    entry(subjects[0], 'open', { sitting: '2026-12-20', register_by: '2026-11-29', study_from: '2026-11-24', study_until: '2026-12-14' }),
    entry(subjects[1], 'registered', { sitting: '2027-02-14', study_from: '2026-12-14', study_until: '2027-01-26' }),
    entry(subjects[2], 'planned', { sitting: '2027-03-21', register_by: '2027-02-28', study_from: '2027-01-26', study_until: '2027-03-30' }),
    entry(subjects[3], 'open', { sitting: '2027-04-18', register_by: '2027-03-28', study_from: '2027-03-30', study_until: '2027-04-10', estimated: true, effort_items: 600, has_items: false }),
    entry(subjects[4], 'not_plannable'),
    entry(subjects[5], 'needs_result', { sitting: '2026-11-15' }),
    entry(subjects[6], 'passed', { sitting: '2026-10-11' })
  ],
  conflicts: [
    { subject_id: 3, subject_name: 'Personalwirtschaft', kind: 'squeezes_other', message: 'Dein Termin für Personalwirtschaft macht die Vorbereitung auf Statistik zu knapp.' },
    { subject_id: 5, subject_name: 'Marketing', kind: 'missing_semester', message: 'Für Semester 6a fehlt das Startdatum.' }
  ],
  order: [1, 2, 3, 4],
  pace_per_day: 9.7,
  fit: fit()
};
const assumed = (extra = {}) => entry(subjects[4], 'open', { sitting: '2028-05-14', register_by: '2028-04-23', study_from: '2027-04-10', study_until: '2028-05-01', assumed_sitting: true, estimated: true, effort_items: 840, has_items: false, ...extra });
const withPlan = (extra) => ({ ...plan, ...extra });
const patched = (entries, patches) => entries.map((e) => (patches[e.subject_id] ? { ...e, ...patches[e.subject_id] } : e));
const keepConflicts = plan.conflicts.filter((c) => c.subject_id !== 5);
const marketing = (extra) => [...plan.entries.filter((e) => e.subject_id !== 5), assumed(extra)];
const planNoFit = withPlan({
  entries: patched(marketing({ sitting: null, register_by: null, feasible: false, study_from: null, study_until: null, assumed_sitting: false }), {
    3: { feasible: false },
    4: { feasible: false }
  }),
  conflicts: [
    ...keepConflicts,
    { subject_id: 5, subject_name: 'Marketing', kind: 'after_course_end', message: 'Passt nicht bis zum Lehrgangsende (30.09.2028). Beim aktuellen Tempo reicht die Zeit für keinen Termin.' }
  ],
  fit: fit({ fits: false, missing: ['Marketing', 'Personalwirtschaft', 'Wirtschaftsrecht'], needed_minutes_per_week: 600, needed_pace_per_day: 16.2 })
});
const planLate = withPlan({
  entries: patched(marketing(), { 2: { sitting: '2028-10-14' }, 3: { sitting: '2028-11-12', register_by: '2028-10-22' } }),
  conflicts: keepConflicts,
  fit: fit({ fits: false, late_attempts: ['Personalwirtschaft', 'Statistik'] })
});
const planMeasured = withPlan({
  pace_per_day: 4.2,
  entries: patched(marketing({ feasible: false }), { 4: { feasible: false } }),
  conflicts: keepConflicts,
  fit: fit({ fits: false, missing: ['Marketing', 'Wirtschaftsrecht'], needed_minutes_per_week: 780, needed_pace_per_day: 13.1, uses_measured_pace: true })
});
const planAssumed = withPlan({ entries: marketing(), conflicts: keepConflicts });
const progress = {
  week: {
    days: ['23', '24', '25', '26', '27', '28', '29'].map((d, i) => ({ date: `2026-11-${d}`, done: i < 2 })),
    goal: 4,
    done_count: 2
  },
  today: { new: 6, target: 17 },
  subjects: subjects.map((s) => ({ subject_id: s.id, introduced: s.introduced_share, solid: s.introduced_share / 2 }))
};
const mocks = [
  { id: 14, started_at: '2026-11-21T17:05:00Z', deadline: '2026-11-21T18:35:00Z', finished_at: '2026-11-21T18:21:00Z', score: 63, passed: true },
  { id: 11, started_at: '2026-11-12T18:40:00Z', deadline: '2026-11-12T20:10:00Z', finished_at: '2026-11-12T20:09:00Z', score: 44, passed: false }
];
const openRuns = [
  { id: 41, subject_id: 1, subject_name: subjects[0].name, created_at: '2026-11-24T07:40:00Z', open_items: 3 },
  { id: 37, subject_id: 2, subject_name: subjects[1].name, created_at: '2026-11-20T20:15:00Z', open_items: 1 }
];
const openMock = { id: 15, started_at: '2026-11-24T08:00:00Z', deadline: '2026-11-24T09:30:00Z', finished_at: null, score: null, passed: null };

const mockSource = (page) => `/api/booklets/1/pdf#page=${page}`;
const mockItems = [
  { id: 21, kind: 'mc', prompt: 'Welcher Produktionsfaktor zählt zu den dispositiven Faktoren?', options: ['Werkstoffe', 'Betriebsmittel', 'Planung', 'Ausführende Arbeit'] },
  { id: 22, kind: 'true_false', statement: 'Das Minimalprinzip strebt ein festes Ergebnis mit möglichst geringem Mitteleinsatz an.' },
  { id: 24, kind: 'cloze', text: 'Das ___ strebt ein festes Ergebnis mit möglichst geringem Mitteleinsatz an.' },
  { id: 23, kind: 'free', prompt: 'Erkläre den Unterschied zwischen Effektivität und Effizienz.' },
  { id: 25, kind: 'mc', prompt: 'Welche Kostenart ändert sich mit der Ausbringungsmenge?', options: ['Fixkosten', 'Variable Kosten', 'Sprungfixe Kosten'] },
  { id: 26, kind: 'true_false', statement: 'Gemeinkosten lassen sich einem Kostenträger direkt zurechnen.' },
  { id: 27, kind: 'free', prompt: 'Wozu dient der Betriebsabrechnungsbogen?' },
  { id: 28, kind: 'cloze', text: 'Kosten, die einem Produkt direkt zugerechnet werden, heißen ___.' }
];
const mockAnswers = [{ choice: 1 }, { value: true }, null, { text: 'Effektivität heißt, das richtige Ziel zu erreichen; Effizienz, es mit wenig Aufwand zu erreichen.' }, { choice: 1 }, null, null, null];
const review = (extra) => ({ score: 0, correct: false, expected: null, explanation: null, feedback: null, missing: [], model_answer: null, grading_unavailable: false, ...extra });
const mockReviews = [
  review({ expected: 'Planung', explanation: 'Planung, Organisation und Kontrolle sind dispositive Faktoren; Betriebsmittel sind Elementarfaktoren.' }),
  review({ score: 100, correct: true, expected: 'Wahr', explanation: 'Beim Minimalprinzip ist das Ergebnis fest und der Einsatz wird minimiert.' }),
  review({ expected: 'Minimalprinzip', explanation: 'Das Maximalprinzip hält dagegen den Einsatz fest.' }),
  review({ score: 80, correct: true, feedback: 'Beide Begriffe sind richtig getrennt.', missing: ['ein Beispiel'], model_answer: 'Effektivität fragt, ob ein Ziel erreicht wird. Effizienz fragt, wie günstig das Verhältnis von Ergebnis zu Aufwand ist.' }),
  review({ score: 100, correct: true, expected: 'Variable Kosten', explanation: 'Variable Kosten steigen und fallen mit der Menge.' }),
  review({ expected: 'Falsch', explanation: 'Gemeinkosten werden über Zuschläge verteilt, Einzelkosten direkt zugerechnet.' }),
  review({ score: null, correct: null, grading_unavailable: true, model_answer: 'Er verteilt die Gemeinkosten auf die Kostenstellen und liefert die Zuschlagssätze.' }),
  review({ score: 100, correct: true, expected: 'Einzelkosten', explanation: 'Einzelkosten lassen sich dem Kostenträger direkt zurechnen.' })
];
const mockAnswersDone = [...mockAnswers.slice(0, 6), { text: 'Damit verteilt man die Gemeinkosten auf die Kostenstellen.' }, { text: 'Einzelkosten' }];
const longAnswer = 'Der Betriebsabrechnungsbogen verteilt die Gemeinkosten, die sich keinem Produkt direkt zurechnen lassen, mit Schlüsseln auf die Kostenstellen. Aus den Summen je Stelle ergeben sich die Zuschlagssätze für Material, Fertigung, Verwaltung und Vertrieb. Mit diesen Sätzen rechnet die Kalkulation die Gemeinkosten auf die Kostenträger. Außerdem zeigt er, wo im Betrieb welche Kosten entstehen, und erlaubt so eine Kontrolle der Kostenstellen über die Zeit.';
const minutes = (m) => new Date(TODAY.getTime() + m * 60_000).toISOString();
const mockExam = (extra = {}, finished = false) => ({
  id: 20, subject_id: 1, subject_name: subjects[0].name, started_at: minutes(-43), deadline: minutes(47),
  finished_at: finished ? minutes(-2) : null, finished, finishing: false, expired: false, now: TODAY.toISOString(),
  entries: mockItems.map((item, n) => {
    const answer = (finished ? mockAnswersDone : mockAnswers)[n];
    return { n, answered: answer !== null, answer, item, source: finished ? mockSource(12 + n) : null, review: finished ? mockReviews[n] : null };
  }),
  result: finished
    ? {
        score: 61, passed: true, pass_mark: 50, pending_self_rating: 1,
        chapters: [
          { chapter_id: 11, title: 'Grundbegriffe der BWL', items: 4, score: 70 },
          { chapter_id: 16, title: 'Kostenartenrechnung', items: 4, score: 50 }
        ]
      }
    : null,
  ...extra
});

const blueprint = (extra = {}) => ({
  status: 'ready', error: null, waiting_reason: null, duration_minutes: 120, total_points: 50, estimated_criteria: false,
  tasks: [
    { key: 'a', title: 'Fehlertext berichtigen', points: 10, kind: 'error_text', alternatives: [{ key: 'a', title: 'Fehlertext berichtigen' }] },
    { key: 'b', title: 'Zeitungsbericht auswerten', points: 15, kind: 'written', alternatives: [{ key: 'b', title: 'Zeitungsbericht auswerten' }] },
    { key: 'c', title: 'Bericht oder Stellungnahme', points: 25, kind: 'written', alternatives: [{ key: 'c1', title: 'Bericht' }, { key: 'c2', title: 'Stellungnahme' }] }
  ],
  stopped_variants: [],
  ...extra
});
const blueprintPending = blueprint({ status: 'pending', tasks: [], duration_minutes: null, total_points: null });
const blueprintWaiting = { ...blueprintPending, waiting_reason: 'Wartet auf das Tagesbudget für die Erzeugung.' };
const blueprintFailed = blueprint({ status: 'failed', tasks: [], duration_minutes: null, total_points: null, error: 'Die Musterklausur ließ sich nicht auswerten: Im PDF ist kein Text zu finden.' });
const article = [
  'Lindenhof. Seit dem Frühjahr wird über die alte Markthalle am Lindenplatz gestritten. Der Stadtrat will das Gebäude für 4,2 Millionen Euro zu einer Stadtteilbibliothek mit Lesecafé umbauen; eine Bürgerinitiative fordert, die Halle als überdachten Wochenmarkt zu erhalten.',
  'Bei einer Anwohnerversammlung am Dienstagabend kamen rund 180 Menschen in die Aula der Gesamtschule. Baudezernentin Petra Holm stellte die Pläne vor: Im Erdgeschoss sollen Lesesäle und ein Kinderbereich entstehen, im Obergeschoss Arbeitsplätze für Schülerinnen und Schüler. „Die Halle steht seit sechs Jahren die meiste Zeit leer“, sagte Holm.',
  'Markthändler Jens Albrecht hielt dagegen. Der Wochenmarkt sei 2019 nur wegen der undichten Dachrinnen auf den Parkplatz ausgewichen. „Mit einer Sanierung für einen Bruchteil des Geldes hätten wir wieder einen Markt im Trockenen“, sagte er unter Beifall.',
  'Eine Entscheidung fällt frühestens im März. Bis dahin will die Verwaltung prüfen, ob sich beides verbinden lässt: Markt am Samstagvormittag, Bibliothek an den übrigen Tagen.'
].join('\n\n');
const examTask = (extra = {}) => ({
  id: 7, subject_id: 1, task_key: 'c', title: 'Bericht oder Stellungnahme', kind: 'written', source: 'generated', points: 25, suggested_minutes: 45,
  intro: 'Bearbeite die Aufgabe in der verlangten Textform.',
  instructions: 'Schreibe für die Schülerzeitung einen sachlichen Bericht über die Anwohnerversammlung zur Markthalle. Gib die Positionen beider Seiten wieder, ohne sie zu bewerten.',
  material: article, lines: null,
  criteria: [{ criterion: 'Inhalt vollständig und richtig wiedergegeben', points: 10 }, { criterion: 'Sachlicher Stil, keine Wertung', points: 8 }, { criterion: 'Aufbau und Sprache', points: 7 }],
  alternative: { key: 'c1', title: 'Bericht' },
  limits: { max_pages: 10, image_max_bytes: 3145728, total_max_bytes: 20971520, text_max_chars: 50000 },
  ...extra
});
const errorExamTask = examTask({
  id: 8, task_key: 'a', title: 'Fehlertext berichtigen', kind: 'error_text', source: 'sample', points: 10, suggested_minutes: 15, intro: '',
  instructions: 'Der folgende Text enthält Fehler in Rechtschreibung, Zeichensetzung und Grammatik. Berichtige jede Zeile.', material: '',
  lines: [
    { text: 'Am Samstag öffnete die Stadtteilbibliothek ihre Türen für alle Interessierten,', errors: 0 },
    { text: 'die sich ein Bild von den Umbauplänen machen wolten. Schon um zehn Uhr', errors: 1 },
    { text: 'standen vor dem Eingang eine lange Schlange, das freute die Leiterin sehr.', errors: 2 },
    { text: 'Viele Besucher fragten, ob es auch einen Bereich für Jugendliche geben wird', errors: 1 }
  ],
  criteria: [{ criterion: 'Fehler gefunden und berichtigt', points: 10 }],
  alternative: { key: 'a', title: 'Fehlertext berichtigen' }
});
const typedAnswer = 'Am Dienstagabend trafen sich rund 180 Anwohnerinnen und Anwohner in der Aula der Gesamtschule, um über die Zukunft der alten Markthalle am Lindenplatz zu sprechen.\n\nBaudezernentin Petra Holm stellte die Pläne der Stadt vor. Die Halle soll für 4,2 Millionen Euro zu einer Stadtteilbibliothek umgebaut werden.';
const examAnswer = (extra = {}) => ({
  id: 50, task_id: 7, practice_exam_id: null, status: 'submitted', error: null, waiting_reason: null, text: typedAnswer, lines: null, pages: 0,
  created_at: '2026-11-24T09:10:00Z', graded_at: null, result: null, expected: null, ...extra
});
const examResult = {
  criteria: [
    { criterion: 'Inhalt vollständig und richtig wiedergegeben', max: 10, awarded: 7.5, comment: 'Die Position der Bürgerinitiative fehlt im zweiten Teil fast ganz.' },
    { criterion: 'Sachlicher Stil, keine Wertung', max: 8, awarded: 6, comment: '„unter großem Beifall“ ist eine Wertung, die nicht ins Material gehört.' },
    { criterion: 'Aufbau und Sprache', max: 7, awarded: 5.5, comment: 'Klarer Einstieg mit den W-Fragen, der Schluss fehlt.' }
  ],
  points: 19, max_points: 25,
  marked_errors: [
    { quote: 'Die Halle steht leer, was echt schade ist.', correction: 'Die Halle steht seit sechs Jahren meist leer.', kind: 'expression' },
    { quote: 'zuende', correction: 'zu Ende', kind: 'spelling' }
  ],
  transcript: 'Am Dienstagabend trafen sich rund 180 Anwohner in der Aula …\nDie Halle steht leer, was echt schade ist. Die Versammlung ging zuende, ohne dass entschieden wurde.',
  feedback: 'Ein solider Bericht mit klarem Einstieg. Gib beide Seiten gleich ausführlich wieder und schließe mit dem weiteren Verfahren (Entscheidung im März).',
  known_errors: null
};
const examExpected = 'Einleitung mit Ort, Zeit und Anlass (Anwohnerversammlung am Dienstagabend, Aula der Gesamtschule, rund 180 Teilnehmende).\n\nHauptteil: Pläne der Stadt (Bibliothek mit Lesecafé, 4,2 Mio. Euro), Gegenposition der Bürgerinitiative (Markt erhalten, Sanierung günstiger).\n\nSchluss: Entscheidung frühestens im März, Prüfung einer gemeinsamen Nutzung.';
const pageSvg = (n) => `<svg xmlns="http://www.w3.org/2000/svg" width="600" height="800" viewBox="0 0 600 800"><rect width="600" height="800" fill="#f4f1ea"/>${Array.from({ length: 18 }, (_, i) => `<path d="M60 ${110 + i * 36} q ${120 + ((i * 37) % 90)} -6 ${440 - ((i * 53) % 160)} 0" stroke="#33415c" stroke-width="3" fill="none"/>`).join('')}<text x="520" y="770" font-size="28" fill="#33415c">${n}</text></svg>`;

const articleTask = examTask({
  id: 9, task_key: 'b', title: 'Zeitungsbericht auswerten', source: 'sample', points: 15, suggested_minutes: 30, intro: '',
  instructions: 'Fasse die Positionen von Stadt und Bürgerinitiative in eigenen Worten zusammen und nenne je ein Argument.',
  criteria: [{ criterion: 'Positionen richtig wiedergegeben', points: 9 }, { criterion: 'Eigene Worte, klare Sprache', points: 6 }],
  alternative: { key: 'b', title: 'Zeitungsbericht auswerten' }
});
const examTasks = [errorExamTask, articleTask, examTask()];
const summaryAnswer = 'Die Stadt will die Halle zur Bibliothek umbauen, weil sie meist leer steht. Die Bürgerinitiative will den Markt zurück und hält eine Sanierung für viel günstiger.';
const practiceExam = (extra = {}) => ({
  id: 30, subject_id: 1, started_at: minutes(-73), deadline: minutes(47), answers_until: minutes(62), finished_at: null, now: minutes(0),
  expired: false, grading: false, pass_mark: 50, points: null, max_points: null, passed: null,
  entries: [
    { task: errorExamTask, answer: null },
    { task: articleTask, answer: examAnswer({ id: 71, task_id: 9, practice_exam_id: 30, text: summaryAnswer, created_at: minutes(-31) }) },
    { task: examTask(), answer: null }
  ],
  ...extra
});
const gradedResult = (task, awarded, feedback) => ({
  criteria: task.criteria.map((c, i) => ({ criterion: c.criterion, max: c.points, awarded: awarded[i], comment: '' })),
  points: awarded.reduce((a, b) => a + b, 0), max_points: task.points, marked_errors: [], transcript: null, feedback, known_errors: null
});
const finishedExam = (awarded, extra = {}) => {
  const total = awarded.flat().reduce((a, b) => a + b, 0);
  return practiceExam({
    finished_at: minutes(-2), points: total, max_points: 50, passed: total >= 25,
    entries: examTasks.map((task, i) => ({
      task,
      answer: examAnswer({
        id: 70 + i, task_id: task.id, practice_exam_id: 30, status: 'graded', created_at: minutes(-20 + i),
        text: i === 0 ? null : i === 1 ? summaryAnswer : null, lines: i === 0 ? task.lines.map((l) => l.text.replace('wolten', 'wollten')) : null,
        pages: i === 2 ? 2 : 0,
        result: i === 2 ? { ...examResult, points: awarded[2].reduce((a, b) => a + b, 0), criteria: examResult.criteria.map((c, j) => ({ ...c, awarded: awarded[2][j] })) } : gradedResult(task, awarded[i], i === 0 ? 'Zwei von vier Fehlern gefunden.' : 'Beide Positionen stimmen, das Argument der Stadt fehlt.'),
        expected: i === 2 ? examExpected : 'Siehe Musterlösung.'
      })
    })),
    ...extra
  });
};
const examPassed = finishedExam([[5], [7, 5], [7.5, 6, 5.5]]);
const examFailed = finishedExam([[2.5], [4, 3], [5, 3.5, 2]]);
const examGrading = finishedExam([[5], [7, 5], [7.5, 6, 5.5]], { points: null, max_points: null, passed: null, grading: true });
examGrading.entries = examGrading.entries.map((e, i) => (i === 2 ? { ...e, answer: { ...e.answer, status: 'grading', result: null, expected: null } } : e));
const examHistory = [
  { id: 33, started_at: minutes(-30), deadline: minutes(90), finished_at: null, points: null, max_points: null, passed: null },
  { id: 31, started_at: '2026-11-20T17:05:00Z', deadline: '2026-11-20T19:05:00Z', finished_at: '2026-11-20T18:58:00Z', points: 31.5, max_points: 50, passed: true },
  { id: 29, started_at: '2026-11-13T16:30:00Z', deadline: '2026-11-13T18:30:00Z', finished_at: '2026-11-13T18:30:00Z', points: 19, max_points: 50, passed: false }
];
const training = [
  { subject_id: 1, subject_name: subjects[0].name, task_key: 'c', task_title: 'Bericht oder Stellungnahme', kind: 'written', points: 25, never_tried: true, share: null, sitting: '2026-12-20' },
  { subject_id: 2, subject_name: subjects[1].name, task_key: 'a', task_title: 'Häufigkeitstabelle auswerten', kind: 'written', points: 20, never_tried: false, share: 0.55, sitting: '2026-12-20' }
];

function practiceExams(method, path) {
  if (method === 'GET' && path === '/api/practice/next') return json(current.training ?? []);
  if (method === 'GET' && path === '/api/subjects/1/practice-exams') return json(current.examHistory ?? []);
  if (!current.practiceExam) return undefined;
  if (method === 'GET' && path === '/api/practice-exams/30') return json(current.practiceExam);
  if (method === 'POST' && path === '/api/practice-exams/30/finish') return json(examGrading);
  return undefined;
}

function exam(method, path) {
  if (method === 'GET' && path === '/api/subjects/1/blueprint') return current.blueprint ? json(current.blueprint) : undefined;
  if (method === 'POST' && /^\/api\/subjects\/1\/practice\/\w+$/.test(path)) return json(examTask());
  if (!current.task) return undefined;
  if (method === 'GET' && path === `/api/exam-tasks/${current.task.id}`) return json(current.task);
  if (method === 'GET' && path === `/api/exam-tasks/${current.task.id}/answers`) {
    return json(current.answer ? [{ id: 50, status: current.answer.status, created_at: current.answer.created_at, points: null, max_points: null }] : []);
  }
  if (method === 'POST' && path === `/api/exam-tasks/${current.task.id}/answers`) return json({ id: 50, status: 'submitted' }, 202);
  if (method === 'GET' && path === '/api/exam-answers/50') return json(current.answer);
  return undefined;
}

const addPhotos = (count) => async (page) => {
  const files = await page.evaluate((n) => Array.from({ length: n }, (_, i) => {
    const canvas = document.createElement('canvas');
    canvas.width = 900;
    canvas.height = 1200;
    const ctx = canvas.getContext('2d');
    if (i > 0) {
      ctx.fillStyle = '#f4f1ea';
      ctx.fillRect(0, 0, 900, 1200);
    }
    ctx.strokeStyle = '#33415c';
    ctx.lineWidth = 4;
    for (let y = 140; y < 1120; y += 52) {
      ctx.beginPath();
      ctx.moveTo(80, y);
      ctx.lineTo(820 - ((y * 7) % 200), y);
      ctx.stroke();
    }
    ctx.fillStyle = '#33415c';
    ctx.font = '48px sans-serif';
    ctx.fillText(String(i + 1), 800, 1160);
    return canvas.toDataURL('image/png').split(',')[1];
  }), count);
  await page.getByLabel('Fotos hinzufügen').setInputFiles(files.map((b64, i) => ({ name: `seite-${i + 1}.png`, mimeType: 'image/png', buffer: Buffer.from(b64, 'base64') })));
  await page.getByRole('list', { name: 'Seiten' }).getByRole('listitem').nth(count - 1).waitFor();
};

function base(method, path) {
  const image = /^\/api\/exam-answers\/\d+\/images\/(\d+)$/.exec(path);
  if (image) return { status: 200, raw: pageSvg(image[1]), type: 'image/svg+xml' };
  const practice = practiceExams(method, path) ?? exam(method, path);
  if (practice) return practice;
  if (method === 'GET' && path === '/api/modules') return json(modules);
  if (method === 'GET' && path === '/api/costs') return json(costs);
  if (method === 'GET' && path === '/api/flags') return json(flags);
  if (method === 'GET' && /^\/api\/modules\/\d+\/chapters$/.test(path)) return json(chapters);
  if (method === 'GET' && path === '/api/runs/current') return json({ run: run(done(intro), mc(1)) });
  if (method === 'GET' && path.startsWith('/api/runs/current?subject_id=')) return json({ run: current.subjectRun ? run(done(intro), mc(1)) : null });
  if (method === 'GET' && path === '/api/runs/open') return json(current.openRuns ?? []);
  if (method === 'GET' && path === '/api/subjects') return json(subjects);
  if (method === 'GET' && /^\/api\/subjects\/\d+$/.test(path)) return json(subjects.find((s) => `/api/subjects/${s.id}` === path));
  if (method === 'GET' && /^\/api\/subjects\/\d+\/mocks$/.test(path)) return json(current.openMock ? [openMock, ...mocks] : mocks);
  if (method === 'GET' && path === `/api/mock/${openMock.id}`) return json({ ...openMock, subject_id: 1, subject_name: subjects[0].name, finished: false, finishing: !current.expiredMock, expired: true, entries: [], result: null });
  if (method === 'GET' && path === '/api/semesters') return json(semesters);
  if (method === 'GET' && path === '/api/plan') return json(current.plan ?? plan);
  if (method === 'GET' && path === '/api/progress') return json(current.today ? { ...progress, today: current.today } : progress);
  if (method === 'GET' && path === '/api/preferences') return json({ study_minutes_per_week: 360, study_days_per_week: 4, new_per_study_day: 17, pace_per_day: 9.7, course_end: null, effective_course_end: '2028-09-30' });
  return undefined;
}

const tabTo = (name) => async (page) => {
  for (let i = 0; i < 40; i++) {
    await page.keyboard.press('Tab');
    if ((await page.evaluate(() => document.activeElement?.textContent?.trim())) === name) return;
  }
  throw new Error(`could not tab to ${name}`);
};

const answerCloze = (text) => async (page) => {
  await page.getByRole('textbox', { name: 'Antwort' }).fill(text);
  await page.getByRole('button', { name: 'Prüfen' }).click();
};

const SCENARIOS = [
  { name: 'home', path: '/', wait: 'a[href="/run"]' },
  { name: 'home-open-runs', path: '/', openRuns, wait: 'text=Offene Fach-Runs' },
  { name: 'nav-focus', path: '/costs', ready: 'text=Dieser Monat', act: tabTo('Module'), wait: 'text=Dieser Monat' },
  { name: 'run-intro', path: '/run', runs: [run(intro, mc(1))], wait: 'text=Neues Kapitel' },
  {
    name: 'run-mc-wrong', path: '/run', runs: [run(mc(0), tf(1))], answer: mcResult(false),
    act: (page) => page.getByRole('button', { name: 'Betriebsmittel' }).click(), wait: 'text=Richtige Antwort'
  },
  {
    name: 'run-mc-correct', path: '/run', runs: [run(mc(0), tf(1))], answer: mcResult(true),
    act: (page) => page.getByRole('button', { name: 'Planung' }).click(), wait: 'text=Richtig'
  },
  { name: 'run-mc-focus', path: '/run', runs: [run(mc(0), tf(1))], act: tabTo('Betriebsmittel'), wait: 'text=Werkstoffe' },
  {
    name: 'run-tf-correct', path: '/run', runs: [run(tf(0))], answer: tfResult(true),
    act: (page) => page.getByRole('button', { name: 'Wahr' }).click(), wait: 'h2:text-is("Richtig")'
  },
  {
    name: 'run-tf-wrong', path: '/run', runs: [run(tf(0))], answer: tfResult(false),
    act: (page) => page.getByRole('button', { name: 'Falsch' }).click(), wait: 'text=Richtige Antwort'
  },
  { name: 'run-cloze-correct', path: '/run', runs: [run(cloze(0))], answer: clozeResult(true), act: answerCloze('Minimalprinzip'), wait: 'h2:text-is("Richtig")' },
  { name: 'run-cloze-wrong', path: '/run', runs: [run(cloze(0))], answer: clozeResult(false), act: answerCloze('Maximalprinzip'), wait: 'text=Richtige Antwort' },
  { name: 'run-free-unavailable', path: '/run', runs: [run(free(0))], wait: 'text=Wusste ich nicht' },
  {
    name: 'run-stale', path: '/run', runs: [run(mc(0), tf(1)), run(done(mc(0)), tf(1))], answer: json({ detail: 'Schon beantwortet' }, 409),
    act: (page) => page.getByRole('button', { name: 'Werkstoffe' }).click(), wait: 'text=anderen Gerät'
  },
  { name: 'run-summary', path: '/run', runs: [run(done(intro), done(mc(1)))], wait: 'button:text-is("Weiterlernen")' },
  { name: 'run-summary-done', path: '/run', runs: [run(done(intro), done(mc(1)))], today: { new: 17, target: 17 }, wait: 'text=Für heute geschafft' },
  { name: 'home-target-reached', path: '/', today: { new: 17, target: 17 }, wait: 'text=Für heute geschafft' },
  { name: 'session-expired', path: '/modules', expired: true, wait: 'text=Sitzung abgelaufen' },
  { name: 'modules', path: '/modules', wait: 'a:text-is("Statistik")' },
  { name: 'module-detail', path: '/modules/1', wait: 'text=Rechtsformen' },
  { name: 'flags', path: '/flags', wait: 'text=Im Heft nachlesen' },
  { name: 'costs', path: '/costs', wait: 'text=Dieser Monat' },
  { name: 'plan', path: '/plan', wait: 'text=Termine' },
  { name: 'plan-fits', path: '/plan', plan: planAssumed, wait: 'text=passen bis zum' },
  { name: 'plan-nofit', path: '/plan', plan: planNoFit, wait: 'text=passen nicht bis zum' },
  { name: 'plan-late', path: '/plan', plan: planLate, wait: 'text=Termin ändern' },
  { name: 'plan-measured', path: '/plan', plan: planMeasured, wait: 'text=Dein Tempo bisher' },
  { name: 'subject-expected', path: '/subjects/4', wait: 'text=geschätzt' },
  { name: 'subject-expected-set', path: '/subjects/3', wait: 'text=Erwartete Hefte' },
  { name: 'subjects', path: '/subjects', wait: 'text=Semesterstarts' },
  { name: 'subject', path: '/subjects/1', wait: 'text=Fragen-Tests' },
  { name: 'subject-blueprint-pending', path: '/subjects/1', blueprint: blueprintPending, wait: 'text=Wird ausgewertet' },
  { name: 'subject-blueprint-waiting', path: '/subjects/1', blueprint: blueprintWaiting, wait: 'text=Tagesbudget' },
  { name: 'subject-blueprint-failed', path: '/subjects/1', blueprint: blueprintFailed, wait: 'text=Nochmal auswerten' },
  {
    name: 'subject-blueprint-ready', path: '/subjects/1', blueprint: blueprint({ estimated_criteria: true }), ready: 'text=Aufgabe üben',
    act: (page) => page.getByRole('region', { name: 'Musterklausur' }).scrollIntoViewIfNeeded(), wait: 'text=Aufgabe üben'
  },
  {
    name: 'subject-blueprint-stopped', path: '/subjects/1', ready: 'text=Neue Aufgaben erneut erzeugen',
    blueprint: blueprint({
      stopped_variants: [
        { task_key: 'c', alternative: 'c2', error: 'Die Aufgabe ließ sich nicht schreiben: Die Antwort des Modells war unvollständig.' },
        { task_key: 'b', alternative: 'b', error: 'Claude war über zwei Stunden lang ausgelastet. Versuch es später noch einmal.' }
      ]
    }),
    act: (page) => page.getByRole('button', { name: 'Neue Aufgaben erneut erzeugen' }).scrollIntoViewIfNeeded(), wait: 'text=Neue Varianten angehalten'
  },
  { name: 'practice-written', path: '/practice/7', task: examTask(), wait: 'text=Abgeben' },
  {
    name: 'practice-photos', path: '/practice/7', task: examTask(), ready: 'textarea',
    act: async (page) => {
      await page.getByRole('textbox', { name: 'Antwort' }).fill('Siehe Fotos, der Schluss ist getippt: Eine Entscheidung fällt frühestens im März.');
      await addPhotos(3)(page);
      await page.getByRole('button', { name: 'Seite 3 nach vorn' }).click();
      await page.getByRole('list', { name: 'Seiten' }).scrollIntoViewIfNeeded();
    },
    wait: 'img[alt="Seite 3"]'
  },
  {
    name: 'practice-error-text', path: '/practice/8', task: errorExamTask, ready: 'textarea',
    act: (page) => page.getByRole('button', { name: /Timer starten/ }).click(), wait: '[role=timer]'
  },
  { name: 'practice-submitted', path: '/practice/7', task: examTask(), answer: examAnswer({ pages: 2, text: null, waiting_reason: 'Wartet auf das Tagesbudget für die Bewertung.' }), wait: 'img[alt="Seite 2"]' },
  { name: 'practice-grading', path: '/practice/7', task: examTask(), answer: examAnswer({ status: 'grading' }), wait: 'text=Wird bewertet' },
  { name: 'practice-failed', path: '/practice/7', task: examTask(), answer: examAnswer({ status: 'failed', error: 'Die Bewertung ist fehlgeschlagen: Die Antwort ließ sich nicht lesen.' }), wait: 'text=Nochmal bewerten' },
  {
    name: 'practice-result', path: '/practice/7', task: examTask(), answer: examAnswer({ status: 'graded', pages: 2, result: examResult, expected: examExpected }),
    ready: 'text=Erwartete Lösung',
    act: async (page) => {
      await page.getByText('Erwartete Lösung').click();
      await page.getByRole('region', { name: 'Bewertung' }).scrollIntoViewIfNeeded();
    },
    wait: 'text=19 / 25 Punkte'
  },
  {
    name: 'practice-result-error-text', path: '/practice/8', task: errorExamTask,
    answer: examAnswer({
      task_id: 8, status: 'graded', text: null,
      lines: errorExamTask.lines.map((l) => l.text.replace('wolten', 'wollten')),
      result: {
        criteria: [{ criterion: 'Fehler gefunden und berichtigt', max: 10, awarded: 2.5, comment: 'Einen von vier Fehlern gefunden.' }],
        points: 2.5, max_points: 10, marked_errors: [], transcript: null, feedback: 'Achte auf Subjekt und Prädikat: „eine lange Schlange stand“.',
        known_errors: [
          { line: 2, wrong: 'wolten', right: 'wollten', kind: 'spelling', corrected: true },
          { line: 3, wrong: 'standen', right: 'stand', kind: 'grammar', corrected: false },
          { line: 3, wrong: 'Schlange, das', right: 'Schlange; das', kind: 'punctuation', corrected: false },
          { line: 4, wrong: 'wird', right: 'wird.', kind: 'punctuation', corrected: false }
        ]
      },
      expected: 'Zeile 2: wollten · Zeile 3: stand, Semikolon · Zeile 4: Punkt am Satzende'
    }),
    wait: 'text=2,5 / 10 Punkte'
  },
  { name: 'exam-running', path: '/exam/30', practiceExam: practiceExam(), wait: '[role=timer]' },
  {
    name: 'exam-running-form', path: '/exam/30', practiceExam: practiceExam(), ready: '[role=timer]',
    act: async (page) => {
      const task = page.getByRole('region', { name: 'Aufgabe 2: Zeitungsbericht auswerten' });
      await task.getByText('Abgegeben', { exact: true }).scrollIntoViewIfNeeded();
      await page.evaluate(() => window.scrollBy(0, 200));
    },
    wait: 'text=Abgegeben'
  },
  { name: 'exam-low-time', path: '/exam/30', practiceExam: practiceExam({ deadline: minutes(3.5), answers_until: minutes(18.5) }), wait: '[role=timer]' },
  { name: 'exam-grace', path: '/exam/30', practiceExam: practiceExam({ deadline: minutes(-4), answers_until: minutes(11), expired: true }), wait: 'text=Die Zeit ist um' },
  {
    name: 'exam-grace-photos', path: '/exam/30', practiceExam: practiceExam({ deadline: minutes(-4), answers_until: minutes(11), expired: true }), ready: 'text=Die Zeit ist um',
    act: async (page) => {
      await page.getByRole('region', { name: 'Aufgabe 3: Bericht oder Stellungnahme' }).getByRole('button', { name: 'Fotos abgeben' }).scrollIntoViewIfNeeded();
    },
    wait: 'text=Fotos abgeben'
  },
  {
    name: 'exam-confirm', path: '/exam/30', practiceExam: practiceExam(), ready: '[role=timer]',
    act: (page) => page.getByRole('button', { name: 'Probeklausur abgeben' }).click(), wait: 'text=Jetzt abgeben'
  },
  { name: 'exam-grading', path: '/exam/30', practiceExam: examGrading, wait: 'text=Wird bewertet' },
  { name: 'exam-passed', path: '/exam/30', practiceExam: examPassed, wait: 'text=Bestanden' },
  { name: 'exam-failed', path: '/exam/30', practiceExam: examFailed, wait: 'text=Nicht bestanden' },
  {
    name: 'subject-exams', path: '/subjects/1', blueprint: blueprint(), examHistory, ready: 'text=Weiter zur Probeklausur',
    act: (page) => page.getByRole('link', { name: 'Weiter zur Probeklausur' }).scrollIntoViewIfNeeded(), wait: 'text=Weiter zur Probeklausur'
  },
  {
    name: 'subject-exams-history', path: '/subjects/1', blueprint: blueprint(), examHistory: examHistory.slice(1), ready: 'text=Probeklausur starten',
    act: (page) => page.getByRole('region', { name: 'Probeklausuren' }).scrollIntoViewIfNeeded(), wait: 'text=Probeklausuren'
  },
  { name: 'home-training', path: '/', training, wait: 'text=Prüfungstraining' },
  { name: 'subject-open', path: '/subjects/1', subjectRun: true, openMock: true, wait: 'text=Auswertung abschließen' },
  { name: 'subject-results', path: '/subjects/7', wait: 'text=Prüfungsversuche' },
  { name: 'subject-attempts', path: '/subjects/6', wait: 'text=Verwerfen' },
  { name: 'subject-expired', path: '/subjects/1', openMock: true, expiredMock: true, wait: 'text=Abgelaufen' },
  { name: 'mock-exam', path: '/mock/20', mock: mockExam(), wait: '[role=timer]' },
  { name: 'mock-free', path: '/mock/20', mock: mockExam(), ready: '[role=timer]', act: (page) => page.getByRole('button', { name: 'Frage 4, beantwortet' }).click(), wait: 'textarea' },
  {
    name: 'mock-overview-tap', path: '/mock/20', mock: mockExam(), ready: '[role=timer]',
    act: async (page) => {
      await page.evaluate(() => window.scrollTo(0, document.body.scrollHeight));
      await page.getByRole('button', { name: 'Frage 7, offen' }).click();
    },
    wait: 'text=Betriebsabrechnungsbogen'
  },
  {
    name: 'mock-long-answer', path: '/mock/20', mock: mockExam(), ready: '[role=timer]',
    act: async (page) => {
      await page.getByRole('button', { name: 'Frage 7, offen' }).click();
      await page.getByRole('textbox', { name: 'Antwort' }).fill(longAnswer);
      await page.getByRole('textbox', { name: 'Antwort' }).evaluate((el) => (el.style.height = `${el.scrollHeight}px`));
      await page.evaluate(() => window.scrollBy(0, 520));
    },
    wait: 'textarea'
  },
  { name: 'mock-low-time', path: '/mock/20', mock: mockExam({ deadline: minutes(3.5) }), ready: '[role=timer]', act: (page) => page.getByRole('button', { name: 'Frage 3, offen' }).click(), wait: 'input[type=text]' },
  { name: 'mock-confirm', path: '/mock/20', mock: mockExam(), ready: '[role=timer]', act: (page) => page.getByRole('button', { name: 'Abgeben', exact: true }).click(), wait: 'text=Jetzt abgeben' },
  { name: 'mock-finishing', path: '/mock/20', mock: mockExam({ deadline: minutes(-1), expired: true }), finish: 'hang', waitUntil: 'load', wait: 'text=Wird ausgewertet' },
  { name: 'mock-stalled', path: '/mock/20', mock: mockExam({ finishing: true }), finish: json({ detail: 'Gateway Timeout' }, 504), wait: 'text=Auswertung fortsetzen' },
  { name: 'mock-result', path: '/mock/20', mock: mockExam({}, true), wait: 'text=Wusste ich nicht' },
  {
    name: 'plan-choose', path: '/plan', ready: 'text=Termine',
    act: (page) => page.getByRole('article', { name: 'Kosten- und Leistungsrechnung' }).getByRole('button', { name: 'Anderen Termin wählen' }).click(),
    wait: 'text=Termin übernehmen'
  },
  { name: 'run-subject', path: '/run?subject=1', runs: [{ ...run(mc(0), tf(1)), subject_id: 1, subject_name: subjects[0].name }], wait: 'text=Fach-Run' }
];

let current = SCENARIOS[0];
let runCalls = 0;

function api(method, path) {
  if (current.expired) return { status: 401, body: { detail: 'unauthorized' } };
  if (path.startsWith('/api/practice-exams/')) return practiceExams(method, path) ?? json({ detail: 'Probeklausur nicht gefunden.' }, 404);
  if (method === 'POST' && path === '/api/runs') {
    const runs = current.runs ?? [run(mc(0))];
    return json(runs[Math.min(runCalls++, runs.length - 1)]);
  }
  if (current.mock && path === '/api/mock/20') return json(current.mock);
  if (current.mock && method === 'POST' && /^\/api\/mock\/20\/answers\/\d+$/.test(path)) return json({ n: Number(path.split('/').pop()), answered: true });
  if (current.mock && method === 'POST' && path === '/api/mock/20/finish') return current.finish ?? json(mockExam({}, true));
  if (method === 'POST' && /\/entries\/\d+\/answer$/.test(path)) {
    const a = current.answer ?? mcResult(true);
    return 'status' in a ? a : json(a);
  }
  if (method === 'POST' && /\/finish$/.test(path)) {
    const today = current.today ?? progress.today;
    return json({ answered: 9, correct: 7, chapters_introduced: ['Grundbegriffe der BWL'], due_tomorrow: 4, today_new: today.new, target_new: today.target });
  }
  return base(method, path) ?? json({ detail: `no fixture for ${method} ${path}` }, 404);
}

const TYPES = { '.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.png': 'image/png', '.svg': 'image/svg+xml', '.woff2': 'font/woff2', '.webmanifest': 'application/manifest+json', '.json': 'application/json' };

const server = createServer((req, res) => {
  const url = new URL(req.url, 'http://localhost');
  if (url.pathname.startsWith('/api/')) {
    const reply = api(req.method, url.pathname + url.search);
    if (reply === 'hang') return;
    const { status, body, raw, type } = reply;
    res.writeHead(status, { 'content-type': type ?? 'application/json' });
    res.end(raw ?? JSON.stringify(body));
    return;
  }
  let file = join(buildDir, decodeURIComponent(url.pathname));
  if (!file.startsWith(buildDir) || !existsSync(file) || statSync(file).isDirectory()) file = join(buildDir, 'index.html');
  res.writeHead(200, { 'content-type': TYPES[extname(file)] ?? 'application/octet-stream' });
  createReadStream(file).pipe(res);
});
await new Promise((ok) => server.listen(0, '127.0.0.1', ok));
const origin = `http://127.0.0.1:${server.address().port}`;
console.log(`serving ${buildDir} on ${origin}, themes: ${THEMES.map((t) => t ?? 'default').join(', ')}`);

const browser = await chromium.launch({
  ...(process.env.CHROMIUM_PATH ? { executablePath: process.env.CHROMIUM_PATH } : {}),
  args: ['--lang=de-DE'],
  env: { ...process.env, LANGUAGE: 'de' }
});
try {
  for (const [vpName, viewport] of Object.entries(VIEWPORTS)) {
    for (const theme of THEMES) {
      for (const scenario of SCENARIOS.filter((s) => !process.env.ONLY || process.env.ONLY.split(',').includes(s.name))) {
        current = scenario;
        runCalls = 0;
        const context = await browser.newContext({ viewport, deviceScaleFactor: 2, locale: 'de-DE' });
        await context.clock.setFixedTime(TODAY);
        if (theme) await context.addInitScript((t) => localStorage.setItem('studyrun-theme', t), theme);
        const page = await context.newPage();
        await page.goto(origin + scenario.path, { waitUntil: scenario.waitUntil ?? 'networkidle' });
        if (scenario.act) {
          await page.locator(scenario.ready ?? 'main button, main a').first().waitFor();
          await scenario.act(page);
        }
        await page.locator(scenario.wait).first().waitFor({ timeout: 5000 });
        await page.waitForTimeout(300);
        const stem = [scenario.name, vpName, theme].filter(Boolean).join('-');
        await page.screenshot({ path: join(outDir, `${stem}.png`) });
        const tall = await page.evaluate(() => document.documentElement.scrollHeight > innerHeight);
        if (tall) await page.screenshot({ path: join(outDir, `${stem}-full.png`), fullPage: true });
        const overflow = await page.evaluate(() => document.documentElement.scrollWidth - innerWidth);
        console.log(`${stem}${tall ? ' (+full)' : ''}${overflow > 0 ? ` OVERFLOW ${overflow}px` : ''}`);
        await context.close();
      }
    }
  }
} finally {
  await browser.close();
  server.closeAllConnections();
  server.close();
}
