import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, within } from '@testing-library/svelte';
import userEvent from '@testing-library/user-event';
import { mockApi } from '#lib/test/mockApi.ts';
import { answer, errorTask, practiceExam as examAt, result, writtenTask } from '#lib/test/examFixtures.ts';
import type { PracticeExam } from '#lib/api/models.ts';

vi.mock('$app/state', () => ({ page: { params: { id: '30' } } }));

import Page from './+page.svelte';

const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json' } });
const task = (n: number, title: string) => screen.findByRole('region', { name: `Aufgabe ${n}: ${title}` });
const practiceExam = (extra: Partial<PracticeExam> = {}) => examAt({ now: new Date().toISOString(), ...extra });

function finished(extra: Partial<PracticeExam> = {}): PracticeExam {
  return practiceExam({
    finished_at: '2026-12-01T10:40:00Z',
    points: 28.5,
    max_points: 40,
    passed: true,
    entries: [
      {
        task: errorTask(),
        answer: answer({
          id: 61, task_id: 8, practice_exam_id: 30, status: 'graded', text: null, lines: ['Der Verein hatte vielleicht zu wenig Stühle.', 'Alle Gäste waren zufrieden.'],
          result: result({ criteria: [{ criterion: 'Fehler gefunden', max: 10, awarded: 6, comment: '' }], points: 6, max_points: 10, marked_errors: [], feedback: 'Gut.' }),
          expected: 'vielleicht'
        })
      },
      { task: writtenTask(), answer: answer({ id: 60, practice_exam_id: 30, status: 'graded', result: result(), expected: 'Musterbericht' }) }
    ],
    ...extra
  });
}

describe('practice exam page', () => {
  beforeEach(() => vi.useFakeTimers({ shouldAdvanceTime: true, now: new Date('2026-12-01T10:00:00Z') }));
  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });

  it('shows every task with its own answer form and a timer counted from the deadline', async () => {
    const { calls, fetchMock } = mockApi({ 'GET /api/practice-exams/30': practiceExam() });
    const { container } = render(Page);
    expect(await screen.findByRole('heading', { name: 'Probeklausur', level: 1 })).toBeInTheDocument();
    expect(screen.getByRole('timer')).toHaveTextContent('1:00:00');
    expect(screen.getByText('0 von 2 abgegeben')).toBeInTheDocument();
    const first = await task(1, 'Fehlertext');
    expect(within(first).getByRole('textbox', { name: 'Zeile 1' })).toBeInTheDocument();
    const second = await task(2, 'Bericht oder Stellungnahme');
    expect(within(second).getByRole('textbox', { name: 'Antwort' })).toBeInTheDocument();
    expect(within(second).getByRole('region', { name: 'Material' })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Zum Fach' })).toHaveAttribute('href', '/subjects/1');
    const ids = [...container.querySelectorAll('[id]')].map((e) => e.id);
    expect(new Set(ids).size).toBe(ids.length);
    expect(calls.every((c) => c.method === 'GET')).toBe(true);
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it('hands in one task and then shows it as handed in', async () => {
    const handedIn = practiceExam({
      entries: [
        { task: errorTask(), answer: null },
        { task: writtenTask(), answer: answer({ id: 60, practice_exam_id: 30, text: 'Am Samstag war das Sommerfest.' }) }
      ]
    });
    let sent = false;
    const { calls } = mockApi({
      'GET /api/practice-exams/30': () => (sent ? handedIn : practiceExam()),
      'POST /api/practice-exams/30/tasks/7/answers': () => {
        sent = true;
        return json(202, { id: 60, status: 'submitted' });
      }
    });
    render(Page);
    const second = await task(2, 'Bericht oder Stellungnahme');
    await userEvent.type(within(second).getByRole('textbox', { name: 'Antwort' }), 'Am Samstag war das Sommerfest.');
    await userEvent.click(within(second).getByRole('button', { name: 'Abgeben' }));
    expect(await within(second).findByText('Abgegeben')).toBeInTheDocument();
    expect(within(second).getByText('Am Samstag war das Sommerfest.')).toBeInTheDocument();
    expect(within(second).queryByRole('textbox')).not.toBeInTheDocument();
    expect(screen.getByText('1 von 2 abgegeben')).toBeInTheDocument();
    expect(calls.find((c) => c.method === 'POST')?.body).toEqual({ text: 'Am Samstag war das Sommerfest.' });
    expect(within(await task(1, 'Fehlertext')).getByRole('textbox', { name: 'Zeile 1' })).toBeInTheDocument();
  });

  it('takes only photos after the deadline, until the grace time ends', async () => {
    vi.setSystemTime(new Date('2026-12-01T11:05:00Z'));
    mockApi({ 'GET /api/practice-exams/30': practiceExam({ expired: true }) });
    render(Page);
    expect(await screen.findByText(/Die Zeit ist um\. Bis 12:15 Uhr kannst du noch Fotos/)).toBeInTheDocument();
    expect(screen.getByRole('timer')).toHaveTextContent('10:00');
    const first = await task(1, 'Fehlertext');
    expect(within(first).queryByRole('textbox')).not.toBeInTheDocument();
    expect(within(first).getByText('Nicht abgegeben')).toBeInTheDocument();
    const second = await task(2, 'Bericht oder Stellungnahme');
    expect(within(second).queryByRole('textbox', { name: 'Antwort' })).not.toBeInTheDocument();
    expect(within(second).getByLabelText('Fotos hinzufügen')).toBeInTheDocument();
  });

  it('switches to photos only when the time runs out on the page', async () => {
    vi.setSystemTime(new Date('2026-12-01T10:59:58Z'));
    mockApi({ 'GET /api/practice-exams/30': practiceExam() });
    render(Page);
    const second = await task(2, 'Bericht oder Stellungnahme');
    await userEvent.type(within(second).getByRole('textbox', { name: 'Antwort' }), 'Entwurf');
    await vi.advanceTimersByTimeAsync(3_000);
    expect(await screen.findByText(/Die Zeit ist um.*Was du schon getippt und nicht abgegeben hast, geht mit den Fotos mit\./)).toBeInTheDocument();
    expect(within(second).queryByRole('textbox', { name: 'Antwort' })).not.toBeInTheDocument();
    expect(within(second).getByText('Dein getippter Entwurf wird mit den Fotos abgegeben.')).toBeInTheDocument();
  });

  it('trusts the server when the device clock runs behind', async () => {
    const late = practiceExam({
      expired: true,
      entries: [
        { task: errorTask(), answer: null },
        { task: writtenTask(), answer: answer({ id: 60, practice_exam_id: 30 }) }
      ]
    });
    let sent = false;
    mockApi({
      'GET /api/practice-exams/30': () => (sent ? late : practiceExam()),
      'POST /api/practice-exams/30/tasks/7/answers': () => {
        sent = true;
        return json(202, { id: 60, status: 'submitted' });
      }
    });
    render(Page);
    const second = await task(2, 'Bericht oder Stellungnahme');
    await userEvent.type(within(second).getByRole('textbox', { name: 'Antwort' }), 'Text');
    await userEvent.click(within(second).getByRole('button', { name: 'Abgeben' }));
    expect(await screen.findByText(/Die Zeit ist um/)).toBeInTheDocument();
    expect(within(await task(1, 'Fehlertext')).getByText('Nicht abgegeben')).toBeInTheDocument();
  });

  it('starts an exam the server calls expired in photo mode even if the clock says otherwise', async () => {
    mockApi({ 'GET /api/practice-exams/30': practiceExam({ expired: true }) });
    render(Page);
    const second = await task(2, 'Bericht oder Stellungnahme');
    expect(within(second).queryByRole('textbox', { name: 'Antwort' })).not.toBeInTheDocument();
    expect(screen.getByText(/Die Zeit ist um/)).toBeInTheDocument();
  });

  it('returns focus to the hand-in button when the learner keeps working', async () => {
    mockApi({ 'GET /api/practice-exams/30': practiceExam() });
    render(Page);
    await userEvent.click(await screen.findByRole('button', { name: 'Probeklausur abgeben' }));
    await userEvent.click(screen.getByRole('button', { name: 'Weiter bearbeiten' }));
    await vi.waitFor(() => expect(screen.getByRole('button', { name: 'Probeklausur abgeben' })).toHaveFocus());
  });

  it('hands the exam in on its own once the grace time is over', async () => {
    vi.setSystemTime(new Date('2026-12-01T11:20:00Z'));
    const { calls } = mockApi({
      'GET /api/practice-exams/30': practiceExam({ expired: true }),
      'POST /api/practice-exams/30/finish': finished()
    });
    render(Page);
    expect(await screen.findByText('28,5 / 40 Punkte')).toBeInTheDocument();
    expect(calls.filter((c) => c.method === 'POST').map((c) => c.path)).toEqual(['/api/practice-exams/30/finish']);
  });

  it('counts the time on the server clock when the device clock runs ahead', async () => {
    vi.setSystemTime(new Date('2026-12-01T11:20:00Z'));
    const { calls } = mockApi({ 'GET /api/practice-exams/30': practiceExam({ now: '2026-12-01T10:00:00Z' }) });
    render(Page);
    const second = await task(2, 'Bericht oder Stellungnahme');
    expect(within(second).getByRole('textbox', { name: 'Antwort' })).toBeInTheDocument();
    expect(screen.getByRole('timer')).toHaveTextContent('1:00:00');
    expect(screen.queryByText(/Die Zeit ist um/)).not.toBeInTheDocument();
    await vi.advanceTimersByTimeAsync(1_000);
    expect(calls.filter((c) => c.method === 'POST')).toHaveLength(0);
  });

  it('hands in on the server clock when the device clock runs behind', async () => {
    const { calls } = mockApi({
      'GET /api/practice-exams/30': practiceExam({ now: '2026-12-01T11:16:00Z', expired: true }),
      'POST /api/practice-exams/30/finish': finished()
    });
    render(Page);
    expect(await screen.findByText('28,5 / 40 Punkte')).toBeInTheDocument();
    expect(calls.filter((c) => c.method === 'POST').map((c) => c.path)).toEqual(['/api/practice-exams/30/finish']);
  });

  it('shows the photo time left on the server clock', async () => {
    mockApi({ 'GET /api/practice-exams/30': practiceExam({ now: '2026-12-01T11:05:00Z', expired: true }) });
    render(Page);
    expect(await screen.findByText(/Die Zeit ist um/)).toBeInTheDocument();
    expect(screen.getByRole('timer')).toHaveTextContent('10:00');
  });

  it('polls once a minute while the grading waits for the budget', async () => {
    const waiting = finished({
      points: null, max_points: null, passed: null, grading: true,
      entries: finished().entries.map((e) => ({
        ...e,
        answer: e.answer && { ...e.answer, status: 'submitted', result: null, expected: null, waiting_reason: 'Wartet auf das Tagesbudget für die Bewertung.' }
      }))
    });
    const { calls } = mockApi({ 'GET /api/practice-exams/30': waiting });
    render(Page);
    expect(await screen.findByText('Wartet auf das Tagesbudget für die Bewertung.')).toBeInTheDocument();
    await vi.advanceTimersByTimeAsync(30_000);
    expect(calls).toHaveLength(1);
    await vi.advanceTimersByTimeAsync(31_000);
    expect(calls).toHaveLength(2);
  });

  it('ignores a poll that was under way when a grading was retried', async () => {
    const broken = finished({ passed: null, grading: true });
    broken.entries[0] = { ...broken.entries[0], answer: { ...broken.entries[0].answer!, status: 'grading', result: null, expected: null } };
    broken.entries[1] = { ...broken.entries[1], answer: answer({ id: 60, practice_exam_id: 30, status: 'failed', error: 'Die Bewertung ist fehlgeschlagen.' }) };
    const stale = { ...broken, grading: false };
    const regrading = finished({ passed: null, grading: true });
    regrading.entries = broken.entries.map((e, i) => (i === 1 ? { ...e, answer: answer({ id: 60, practice_exam_id: 30, status: 'grading' }) } : e));
    let gets = 0;
    let release = () => {};
    const { calls } = mockApi({
      'GET /api/practice-exams/30': () => {
        gets++;
        if (gets === 1) return broken;
        if (gets === 2) return new Promise((done) => (release = () => done(stale)));
        return regrading;
      },
      'POST /api/exam-answers/60/retry': () => json(202, answer({ id: 60, practice_exam_id: 30, status: 'grading' }))
    });
    render(Page);
    const second = await task(2, 'Bericht oder Stellungnahme');
    await vi.advanceTimersByTimeAsync(3_100);
    await vi.waitFor(() => expect(gets).toBe(2));
    await userEvent.click(within(second).getByRole('button', { name: 'Nochmal bewerten' }));
    await vi.waitFor(() => expect(gets).toBe(3));
    release();
    await vi.advanceTimersByTimeAsync(100);
    expect(within(second).queryByRole('button', { name: 'Nochmal bewerten' })).not.toBeInTheDocument();
    await vi.advanceTimersByTimeAsync(3_100);
    expect(calls.filter((c) => c.method === 'GET').length).toBeGreaterThanOrEqual(4);
  });

  it('asks before handing in, then polls the grading and shows the total against the pass mark', async () => {
    let polls = 0;
    const grading = finished({
      points: null, max_points: null, passed: null, grading: true,
      entries: finished().entries.map((e) => ({ ...e, answer: e.answer && { ...e.answer, status: 'grading', result: null, expected: null } }))
    });
    const { calls } = mockApi({
      'GET /api/practice-exams/30': () => (polls++ === 0 ? practiceExam() : polls < 3 ? grading : finished()),
      'POST /api/practice-exams/30/finish': grading
    });
    const { container } = render(Page);
    await userEvent.click(await screen.findByRole('button', { name: 'Probeklausur abgeben' }));
    const confirm = screen.getByRole('group', { name: 'Abgeben?' });
    expect(within(confirm).getByText(/2 von 2 Aufgaben sind noch nicht abgegeben/)).toBeInTheDocument();
    await userEvent.click(within(confirm).getByRole('button', { name: 'Jetzt abgeben' }));
    const live = container.querySelector('[aria-live="polite"]');
    await vi.waitFor(() => expect(live).toHaveTextContent('Wird bewertet'));
    expect(screen.queryByRole('textbox')).not.toBeInTheDocument();
    await vi.advanceTimersByTimeAsync(3_100);
    expect(screen.queryByText('28,5 / 40 Punkte')).not.toBeInTheDocument();
    await vi.advanceTimersByTimeAsync(3_100);
    const total = await screen.findByRole('region', { name: 'Ergebnis' });
    expect(within(total).getByText('28,5 / 40 Punkte')).toBeInTheDocument();
    expect(within(total).getByText('Bestanden')).toBeInTheDocument();
    expect(within(total).getByText(/bestanden ab 50 %/)).toBeInTheDocument();
    expect(live).toHaveTextContent('Bewertung fertig.');
    expect(container.querySelectorAll('[aria-live="polite"]')[0]).toBe(live);
    const second = await task(2, 'Bericht oder Stellungnahme');
    expect(within(second).getByText('22,5 / 30 Punkte')).toBeInTheDocument();
    expect(within(await task(1, 'Fehlertext')).getByText('6 / 10 Punkte')).toBeInTheDocument();
    await vi.advanceTimersByTimeAsync(10_000);
    expect(calls.filter((c) => c.path === '/api/practice-exams/30' && c.method === 'GET')).toHaveLength(3);
  });

  it('says when the exam was not passed', async () => {
    mockApi({ 'GET /api/practice-exams/30': finished({ points: 16, passed: false }) });
    render(Page);
    const total = await screen.findByRole('region', { name: 'Ergebnis' });
    expect(within(total).getByText('16 / 40 Punkte')).toBeInTheDocument();
    expect(within(total).getByText('Nicht bestanden')).toBeInTheDocument();
  });

  it('grades a failed task again', async () => {
    const broken = finished({ passed: null });
    broken.entries[1] = { ...broken.entries[1], answer: answer({ id: 60, practice_exam_id: 30, status: 'failed', error: 'Die Bewertung ist fehlgeschlagen.' }) };
    let retried = false;
    const { calls } = mockApi({
      'GET /api/practice-exams/30': () => (retried ? finished({ grading: true, passed: null }) : broken),
      'POST /api/exam-answers/60/retry': () => {
        retried = true;
        return json(202, answer({ id: 60, practice_exam_id: 30 }));
      }
    });
    render(Page);
    const second = await task(2, 'Bericht oder Stellungnahme');
    expect(within(second).getByRole('alert')).toHaveTextContent('Die Bewertung ist fehlgeschlagen.');
    expect(within(await screen.findByRole('region', { name: 'Ergebnis' })).getByText(/Eine Aufgabe ist noch nicht bewertet/)).toBeInTheDocument();
    await userEvent.click(within(second).getByRole('button', { name: 'Nochmal bewerten' }));
    expect(await screen.findByText(/Wird bewertet/)).toBeInTheDocument();
    expect(calls.some((c) => c.method === 'POST' && c.path === '/api/exam-answers/60/retry')).toBe(true);
  });

  it('shows a refused retry only at the task it belongs to', async () => {
    const broken = finished({ passed: null });
    broken.entries = broken.entries.map((e, i) => ({
      ...e,
      answer: answer({ id: 60 + i, task_id: e.task.id, practice_exam_id: 30, status: 'failed', error: 'Die Bewertung ist fehlgeschlagen.' })
    }));
    mockApi({
      'GET /api/practice-exams/30': broken,
      'POST /api/exam-answers/60/retry': () => json(409, { detail: 'Die Antwort wird schon bewertet.' })
    });
    render(Page);
    const first = await task(1, 'Fehlertext');
    await userEvent.click(within(first).getByRole('button', { name: 'Nochmal bewerten' }));
    expect(await within(first).findByText('Die Antwort wird schon bewertet.')).toBeInTheDocument();
    expect(within(await task(2, 'Bericht oder Stellungnahme')).queryByText('Die Antwort wird schon bewertet.')).not.toBeInTheDocument();
  });

  it('says when the exam cannot be loaded', async () => {
    mockApi({ 'GET /api/practice-exams/30': () => json(404, { detail: 'Probeklausur nicht gefunden.' }) });
    render(Page);
    expect(await screen.findByRole('alert')).toHaveTextContent('Probeklausur nicht gefunden.');
  });
});
