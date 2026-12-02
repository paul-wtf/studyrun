import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, within } from '@testing-library/svelte';
import userEvent from '@testing-library/user-event';
import { mockApi } from '#lib/test/mockApi.ts';
import { blueprint, examSummary, practiceExam, writtenTask } from '#lib/test/examFixtures.ts';

const nav = vi.hoisted(() => ({ goto: vi.fn() }));
vi.mock('$app/navigation', () => nav);

import BlueprintCard from './BlueprintCard.svelte';

const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json' } });
const none = () => json(404, { detail: 'Für dieses Fach gibt es noch keine Musterklausur.' });
const pdf = (name: string) => new File(['%PDF'], name, { type: 'application/pdf' });

describe('BlueprintCard', () => {
  beforeEach(() => vi.useFakeTimers({ shouldAdvanceTime: true }));
  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
    nav.goto.mockReset();
  });

  it('uploads the sample exam with its marking guide and then waits for the extraction', async () => {
    const { calls } = mockApi({
      'GET /api/subjects/1/blueprint': none,
      'POST /api/subjects/1/blueprint': () => json(202, blueprint({ status: 'pending', tasks: [], duration_minutes: null, total_points: null }))
    });
    render(BlueprintCard, { subjectId: 1 });
    const card = await screen.findByRole('region', { name: 'Musterklausur' });
    expect(await within(card).findByRole('button', { name: 'Hochladen' })).toBeDisabled();
    await userEvent.upload(within(card).getByLabelText('Klausur (PDF)'), pdf('klausur.pdf'));
    await userEvent.upload(within(card).getByLabelText('Bewertungshinweise (PDF, optional)'), pdf('loesung.pdf'));
    await userEvent.click(within(card).getByRole('button', { name: 'Hochladen' }));
    expect(await within(card).findByText(/Wird ausgewertet/)).toBeInTheDocument();
    const post = calls.find((c) => c.method === 'POST');
    expect(post?.body).toMatchObject({ exam: expect.any(File), guide: expect.any(File) });
    expect((post?.body as { exam: File }).exam.name).toBe('klausur.pdf');
  });

  it('sends the exam alone when no marking guide is picked and shows a rejected upload', async () => {
    const { calls } = mockApi({
      'GET /api/subjects/1/blueprint': none,
      'POST /api/subjects/1/blueprint': () => json(422, { detail: 'Klausur: Das PDF enthält keinen Text.' })
    });
    render(BlueprintCard, { subjectId: 1 });
    await userEvent.upload(await screen.findByLabelText('Klausur (PDF)'), pdf('klausur.pdf'));
    await userEvent.click(screen.getByRole('button', { name: 'Hochladen' }));
    expect(await screen.findByText('Klausur: Das PDF enthält keinen Text.')).toBeInTheDocument();
    expect(Object.keys(calls.find((c) => c.method === 'POST')?.body as object)).toEqual(['exam']);
  });

  it('polls a pending blueprint every few seconds and then lists the tasks', async () => {
    let n = 0;
    const { calls } = mockApi({
      'GET /api/subjects/1/blueprint': () => (n++ === 0 ? blueprint({ status: 'pending', tasks: [] }) : blueprint())
    });
    render(BlueprintCard, { subjectId: 1 });
    expect(await screen.findByText(/Wird ausgewertet/)).toBeInTheDocument();
    await vi.advanceTimersByTimeAsync(3_100);
    expect(await screen.findByText('Fehlertext')).toBeInTheDocument();
    await vi.advanceTimersByTimeAsync(10_000);
    expect(calls.filter((c) => c.path === '/api/subjects/1/blueprint')).toHaveLength(2);
  });

  it('shows why a pending blueprint waits and polls only once a minute then', async () => {
    let n = 0;
    const { calls } = mockApi({
      'GET /api/subjects/1/blueprint': () =>
        n++ === 0
          ? blueprint({ status: 'pending', tasks: [], waiting_reason: 'Wartet auf das Tagesbudget für die Erzeugung.' })
          : blueprint()
    });
    render(BlueprintCard, { subjectId: 1 });
    expect(await screen.findByText('Wartet auf das Tagesbudget für die Erzeugung.')).toBeInTheDocument();
    await vi.advanceTimersByTimeAsync(30_000);
    expect(calls).toHaveLength(1);
    await vi.advanceTimersByTimeAsync(31_000);
    expect(await screen.findByText('Fehlertext')).toBeInTheDocument();
    expect(calls).toHaveLength(2);
  });

  it('ignores a poll that was under way when a new sample exam was uploaded', async () => {
    let gets = 0;
    let release = () => {};
    mockApi({
      'GET /api/subjects/1/blueprint': () => {
        gets++;
        if (gets === 1) return blueprint({ status: 'pending', tasks: [] });
        if (gets === 2) return new Promise((done) => (release = () => done(blueprint({ status: 'failed', tasks: [], error: 'Alte Klausur kaputt.' }))));
        return blueprint({ status: 'pending', tasks: [] });
      },
      'POST /api/subjects/1/blueprint': () => json(202, blueprint({ status: 'pending', tasks: [] }))
    });
    render(BlueprintCard, { subjectId: 1 });
    await screen.findByText(/Wird ausgewertet/);
    await vi.advanceTimersByTimeAsync(3_100);
    await vi.waitFor(() => expect(gets).toBe(2));
    await userEvent.click(screen.getByText('Andere Musterklausur hochladen'));
    await userEvent.upload(screen.getByLabelText('Klausur (PDF)'), pdf('neu.pdf'));
    await userEvent.click(screen.getByRole('button', { name: 'Hochladen' }));
    await vi.waitFor(() => expect(screen.getByRole('button', { name: 'Hochladen' })).toBeDisabled());
    release();
    await vi.advanceTimersByTimeAsync(100);
    expect(screen.queryByText('Alte Klausur kaputt.')).not.toBeInTheDocument();
    expect(screen.getByText(/Wird ausgewertet/)).toBeInTheDocument();
    await vi.advanceTimersByTimeAsync(3_100);
    expect(gets).toBe(3);
  });

  it('announces the extraction status in one live region', async () => {
    let n = 0;
    mockApi({
      'GET /api/subjects/1/blueprint': () =>
        n++ === 0 ? blueprint({ status: 'pending', tasks: [], waiting_reason: 'Wartet auf das Tagesbudget für die Erzeugung.' }) : blueprint()
    });
    const { container } = render(BlueprintCard, { subjectId: 1 });
    await screen.findByText(/Wird ausgewertet/);
    const live = container.querySelectorAll('[aria-live="polite"]');
    expect(live).toHaveLength(1);
    expect(live[0]).toHaveTextContent('Wird ausgewertet');
    expect(live[0]).toHaveTextContent('Wartet auf das Tagesbudget für die Erzeugung.');
    await vi.advanceTimersByTimeAsync(60_100);
    await screen.findByText('Fehlertext');
    expect(container.querySelectorAll('[aria-live="polite"]')[0]).toBe(live[0]);
    expect(live[0]).toHaveTextContent('Auswertung fertig.');
  });

  it('shows a failed extraction and retries it', async () => {
    const { calls } = mockApi({
      'GET /api/subjects/1/blueprint': blueprint({ status: 'failed', tasks: [], error: 'Die Klausur ließ sich nicht auswerten.' }),
      'POST /api/subjects/1/blueprint/retry': () => json(202, blueprint({ status: 'pending', tasks: [] }))
    });
    render(BlueprintCard, { subjectId: 1 });
    expect(await screen.findByRole('alert')).toHaveTextContent('Die Klausur ließ sich nicht auswerten.');
    await userEvent.click(screen.getByRole('button', { name: 'Nochmal auswerten' }));
    expect(await screen.findByText(/Wird ausgewertet/)).toBeInTheDocument();
    expect(calls.some((c) => c.method === 'POST' && c.path === '/api/subjects/1/blueprint/retry')).toBe(true);
  });

  it('lists the tasks with points and alternatives and says when criteria are estimated', async () => {
    mockApi({ 'GET /api/subjects/1/blueprint': blueprint({ estimated_criteria: true }) });
    render(BlueprintCard, { subjectId: 1 });
    const list = await screen.findByRole('list', { name: 'Aufgaben' });
    const items = within(list).getAllByRole('listitem');
    expect(items).toHaveLength(2);
    expect(items[0]).toHaveTextContent('Fehlertext');
    expect(items[0]).toHaveTextContent('10 Punkte');
    expect(items[1]).toHaveTextContent('Bericht oder Stellungnahme');
    expect(items[1]).toHaveTextContent('Eine von 2 Varianten: Bericht, Stellungnahme');
    expect(screen.getByText('120 Minuten · 40 Punkte')).toBeInTheDocument();
    expect(screen.getByText(/die Bewertungskriterien geschätzt/)).toBeInTheDocument();
  });

  it('hands out a task and opens it', async () => {
    const { calls } = mockApi({
      'GET /api/subjects/1/blueprint': blueprint(),
      'POST /api/subjects/1/practice/b': writtenTask({ id: 7 })
    });
    render(BlueprintCard, { subjectId: 1 });
    await userEvent.click(await screen.findByRole('button', { name: 'Aufgabe üben: Bericht oder Stellungnahme' }));
    await vi.waitFor(() => expect(nav.goto).toHaveBeenCalledWith('/practice/7'));
    expect(calls.filter((c) => c.method === 'POST')).toHaveLength(1);
  });

  it('starts a practice exam and opens it', async () => {
    const { calls } = mockApi({
      'GET /api/subjects/1/blueprint': blueprint(),
      'POST /api/subjects/1/practice-exams': () => json(201, practiceExam({ id: 31 }))
    });
    render(BlueprintCard, { subjectId: 1 });
    await userEvent.click(await screen.findByRole('button', { name: 'Probeklausur starten' }));
    await vi.waitFor(() => expect(nav.goto).toHaveBeenCalledWith('/exam/31'));
    expect(calls.filter((c) => c.method === 'POST').map((c) => c.path)).toEqual(['/api/subjects/1/practice-exams']);
    expect(screen.getByText('2 Aufgaben in 120 Minuten, bewertet erst nach der Abgabe.')).toBeInTheDocument();
  });

  it('continues an open practice exam instead of starting one', async () => {
    mockApi({ 'GET /api/subjects/1/blueprint': blueprint() });
    render(BlueprintCard, { subjectId: 1, openExamId: 30 });
    expect(await screen.findByRole('link', { name: 'Weiter zur Probeklausur' })).toHaveAttribute('href', '/exam/30');
    expect(screen.queryByRole('button', { name: 'Probeklausur starten' })).not.toBeInTheDocument();
  });

  it('opens the practice exam that is already running when the server says so', async () => {
    mockApi({
      'GET /api/subjects/1/blueprint': blueprint(),
      'POST /api/subjects/1/practice-exams': () => json(409, { detail: 'Für dieses Fach läuft schon eine Probeklausur.' }),
      'GET /api/subjects/1/practice-exams': [examSummary({ id: 33, finished_at: null, points: null, max_points: null, passed: null }), examSummary()]
    });
    render(BlueprintCard, { subjectId: 1 });
    await userEvent.click(await screen.findByRole('button', { name: 'Probeklausur starten' }));
    await vi.waitFor(() => expect(nav.goto).toHaveBeenCalledWith('/exam/33'));
  });

  it('shows why a practice exam cannot start', async () => {
    mockApi({
      'GET /api/subjects/1/blueprint': blueprint(),
      'POST /api/subjects/1/practice-exams': () => json(409, { detail: 'Die nächste Variante wird gerade erzeugt.' }),
      'GET /api/subjects/1/practice-exams': [examSummary()]
    });
    render(BlueprintCard, { subjectId: 1 });
    await userEvent.click(await screen.findByRole('button', { name: 'Probeklausur starten' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Die nächste Variante wird gerade erzeugt. Versuch es später noch einmal.');
    expect(nav.goto).not.toHaveBeenCalled();
  });

  it('shows why no task is ready yet and lets the learner try again later', async () => {
    let n = 0;
    mockApi({
      'GET /api/subjects/1/blueprint': blueprint(),
      'POST /api/subjects/1/practice/a': () =>
        n++ === 0 ? json(409, { detail: 'Die nächste Variante wird gerade erzeugt.' }) : writtenTask({ id: 9 })
    });
    render(BlueprintCard, { subjectId: 1 });
    await userEvent.click(await screen.findByRole('button', { name: 'Aufgabe üben: Fehlertext' }));
    expect(await screen.findByText(/Die nächste Variante wird gerade erzeugt\. Versuch es später noch einmal\./)).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Aufgabe üben: Fehlertext' }));
    await vi.waitFor(() => expect(nav.goto).toHaveBeenCalledWith('/practice/9'));
  });

  it('does not repeat the advice to try again when the server already gives it', async () => {
    const detail = 'Eine neue Variante dieser Aufgabe wird gerade geschrieben. Versuch es in ein paar Minuten noch einmal.';
    mockApi({
      'GET /api/subjects/1/blueprint': blueprint(),
      'POST /api/subjects/1/practice/a': () => json(409, { detail }),
      'POST /api/subjects/1/practice-exams': () => json(409, { detail: `Aufgabe „Fehlertext“: ${detail}` }),
      'GET /api/subjects/1/practice-exams': [examSummary()]
    });
    render(BlueprintCard, { subjectId: 1 });
    await userEvent.click(await screen.findByRole('button', { name: 'Aufgabe üben: Fehlertext' }));
    expect((await screen.findByRole('alert')).textContent).toBe(detail);
    await userEvent.click(screen.getByRole('button', { name: 'Probeklausur starten' }));
    await vi.waitFor(() => expect(screen.getAllByRole('alert')).toHaveLength(2));
    expect(screen.getAllByRole('alert')[1].textContent).toBe(`Aufgabe „Fehlertext“: ${detail}`);
  });

  it('calls the marking guide by the name the server uses', async () => {
    mockApi({ 'GET /api/subjects/1/blueprint': blueprint({ estimated_criteria: true }) });
    render(BlueprintCard, { subjectId: 1 });
    expect(await screen.findByText('Ohne Bewertungshinweise sind die Bewertungskriterien geschätzt.')).toBeInTheDocument();
    await userEvent.click(screen.getByText('Andere Musterklausur hochladen'));
    expect(screen.getByLabelText('Bewertungshinweise (PDF, optional)')).toBeInTheDocument();
    expect(screen.queryByText(/Lösungshinweis/)).not.toBeInTheDocument();
  });

  it('shows the variants that stopped after failing and starts them again', async () => {
    const stopped = blueprint({
      stopped_variants: [
        { task_key: 'b', alternative: 'b2', error: 'Die Aufgabe ließ sich nicht schreiben: Das Material fehlt.' },
        { task_key: 'a', alternative: 'a', error: null }
      ]
    });
    const { calls } = mockApi({
      'GET /api/subjects/1/blueprint': stopped,
      'POST /api/subjects/1/blueprint/variants/retry': () => json(202, blueprint())
    });
    const { container } = render(BlueprintCard, { subjectId: 1 });
    const box = await screen.findByRole('group', { name: 'Neue Varianten angehalten' });
    const items = within(box).getAllByRole('listitem');
    expect(items[0]).toHaveTextContent('Bericht oder Stellungnahme · Stellungnahme');
    expect(items[0]).toHaveTextContent('Die Aufgabe ließ sich nicht schreiben: Das Material fehlt.');
    expect(items[1]).toHaveTextContent('Fehlertext');
    await userEvent.click(within(box).getByRole('button', { name: 'Neue Aufgaben erneut erzeugen' }));
    await vi.waitFor(() => expect(screen.queryByRole('group', { name: 'Neue Varianten angehalten' })).not.toBeInTheDocument());
    expect(container.querySelector('[aria-live="polite"]')).toHaveTextContent('Neue Aufgaben werden erzeugt.');
    expect(calls.filter((c) => c.method === 'POST').map((c) => c.path)).toEqual(['/api/subjects/1/blueprint/variants/retry']);
  });

  it('shows why the stopped variants cannot start again', async () => {
    mockApi({
      'GET /api/subjects/1/blueprint': blueprint({ stopped_variants: [{ task_key: 'a', alternative: 'a', error: 'Kaputt.' }] }),
      'POST /api/subjects/1/blueprint/variants/retry': () => json(409, { detail: 'Keine Variante wartet auf einen neuen Versuch.' })
    });
    render(BlueprintCard, { subjectId: 1 });
    await userEvent.click(await screen.findByRole('button', { name: 'Neue Aufgaben erneut erzeugen' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Keine Variante wartet auf einen neuen Versuch.');
  });

  it('offers no restart while every variant is fine', async () => {
    mockApi({ 'GET /api/subjects/1/blueprint': blueprint() });
    render(BlueprintCard, { subjectId: 1 });
    await screen.findByText('Fehlertext');
    expect(screen.queryByRole('button', { name: 'Neue Aufgaben erneut erzeugen' })).not.toBeInTheDocument();
  });

  it('replaces a ready blueprint with a new upload', async () => {
    mockApi({
      'GET /api/subjects/1/blueprint': blueprint(),
      'POST /api/subjects/1/blueprint': () => json(202, blueprint({ status: 'pending', tasks: [] }))
    });
    render(BlueprintCard, { subjectId: 1 });
    await screen.findByText('Fehlertext');
    await userEvent.click(screen.getByText('Andere Musterklausur hochladen'));
    await userEvent.upload(screen.getByLabelText('Klausur (PDF)'), pdf('neu.pdf'));
    await userEvent.click(screen.getByRole('button', { name: 'Hochladen' }));
    expect(await screen.findByText(/Wird ausgewertet/)).toBeInTheDocument();
  });
});
