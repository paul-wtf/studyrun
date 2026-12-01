import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, within } from '@testing-library/svelte';
import userEvent from '@testing-library/user-event';
import { mockApi } from '#lib/test/mockApi.ts';
import { answer, errorTask, result, writtenTask } from '#lib/test/examFixtures.ts';

const nav = vi.hoisted(() => ({ goto: vi.fn() }));
const params = vi.hoisted(() => ({ taskId: '7' }));
vi.mock('$app/state', () => ({ page: { params } }));
vi.mock('$app/navigation', () => nav);

import Page from './+page.svelte';

const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json' } });
const summary = (id: number, status = 'graded') => ({ id, status, created_at: '2026-12-01T10:00:00Z', points: null, max_points: null });

describe('practice page', () => {
  beforeEach(() => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    params.taskId = '7';
  });
  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
    nav.goto.mockReset();
  });

  it('shows the task with its material and criteria without handing out a new one', async () => {
    const { calls } = mockApi({ 'GET /api/exam-tasks/7': writtenTask(), 'GET /api/exam-tasks/7/answers': [] });
    render(Page);
    expect(await screen.findByRole('heading', { name: 'Bericht oder Stellungnahme', level: 1 })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Zum Fach' })).toHaveAttribute('href', '/subjects/1');
    expect(screen.getByText('30 Punkte · etwa 60 Minuten · Neue Variante · Bericht')).toBeInTheDocument();
    const material = screen.getByRole('region', { name: 'Material' });
    expect(within(material).getAllByText(/Sommerfest|Strom/).map((p) => p.tagName)).toEqual(['P', 'P']);
    expect(screen.getByText(/Schreibe einen sachlichen Bericht/)).toBeInTheDocument();
    expect(screen.getByText('Sachlichkeit')).toBeInTheDocument();
    expect(screen.getByRole('textbox', { name: 'Antwort' })).toBeInTheDocument();
    expect(calls.every((c) => c.method === 'GET')).toBe(true);
  });

  it('runs an optional timer over the suggested time', async () => {
    mockApi({ 'GET /api/exam-tasks/7': writtenTask(), 'GET /api/exam-tasks/7/answers': [] });
    render(Page);
    expect(screen.queryByRole('timer')).not.toBeInTheDocument();
    await userEvent.click(await screen.findByRole('button', { name: 'Timer starten (60 Min.)' }));
    expect(screen.getByRole('timer')).toHaveTextContent('1:00:00');
    await vi.advanceTimersByTimeAsync(60 * 60_000 + 500);
    expect(await screen.findByText('Die vorgeschlagene Zeit ist um.')).toBeInTheDocument();
  });

  it('submits, polls while the answer is graded and then shows the result', async () => {
    let state = 0;
    const { calls } = mockApi({
      'GET /api/exam-tasks/7': writtenTask(),
      'GET /api/exam-tasks/7/answers': [],
      'POST /api/exam-tasks/7/answers': () => json(202, { id: 50, status: 'submitted' }),
      'GET /api/exam-answers/50': () =>
        [answer(), answer({ status: 'grading' }), answer({ status: 'graded', result: result(), expected: 'Musterbericht' })][Math.min(state++, 2)]
    });
    render(Page);
    await userEvent.type(await screen.findByRole('textbox', { name: 'Antwort' }), 'Am Samstag fand das Sommerfest statt.');
    await userEvent.click(screen.getByRole('button', { name: 'Abgeben' }));
    expect(await screen.findByText(/Eingereicht/)).toBeInTheDocument();
    expect(screen.queryByRole('textbox', { name: 'Antwort' })).not.toBeInTheDocument();
    await vi.advanceTimersByTimeAsync(3_100);
    expect(await screen.findByText(/Wird bewertet/)).toBeInTheDocument();
    await vi.advanceTimersByTimeAsync(3_100);
    expect(await screen.findByText('22,5 / 30 Punkte')).toBeInTheDocument();
    await vi.advanceTimersByTimeAsync(10_000);
    expect(calls.filter((c) => c.path === '/api/exam-answers/50')).toHaveLength(3);
  });

  it('shows the latest answer after a reload, with its pages', async () => {
    mockApi({
      'GET /api/exam-tasks/7': writtenTask(),
      'GET /api/exam-tasks/7/answers': [summary(51, 'submitted'), summary(50)],
      'GET /api/exam-answers/51': answer({ id: 51, pages: 2, text: null, waiting_reason: 'Wartet auf das Tagesbudget für die Bewertung.' })
    });
    render(Page);
    expect(await screen.findByText('Wartet auf das Tagesbudget für die Bewertung.')).toBeInTheDocument();
    const pages = screen.getByRole('list', { name: 'Deine Seiten' });
    expect(within(pages).getAllByRole('img').map((i) => i.getAttribute('src'))).toEqual([
      '/api/exam-answers/51/images/1',
      '/api/exam-answers/51/images/2'
    ]);
  });

  it('shows a failed grading and grades again', async () => {
    let retried = false;
    const { calls } = mockApi({
      'GET /api/exam-tasks/7': writtenTask(),
      'GET /api/exam-tasks/7/answers': [summary(50, 'failed')],
      'GET /api/exam-answers/50': () =>
        retried ? answer({ status: 'grading' }) : answer({ status: 'failed', error: 'Die Bewertung ist fehlgeschlagen.' }),
      'POST /api/exam-answers/50/retry': () => {
        retried = true;
        return json(202, answer());
      }
    });
    render(Page);
    expect(await screen.findByText('Die Bewertung ist fehlgeschlagen.')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Nochmal bewerten' }));
    expect(await screen.findByText(/Eingereicht/)).toBeInTheDocument();
    await vi.advanceTimersByTimeAsync(3_100);
    expect(await screen.findByText(/Wird bewertet/)).toBeInTheDocument();
    expect(calls.some((c) => c.method === 'POST' && c.path === '/api/exam-answers/50/retry')).toBe(true);
  });

  it('offers another variant or another try after the result', async () => {
    mockApi({
      'GET /api/exam-tasks/7': writtenTask(),
      'GET /api/exam-tasks/7/answers': [summary(50)],
      'GET /api/exam-answers/50': answer({ status: 'graded', result: result(), expected: 'Musterbericht' }),
      'POST /api/subjects/1/practice/b': writtenTask({ id: 12 })
    });
    render(Page);
    await userEvent.click(await screen.findByRole('button', { name: 'Nochmal beantworten' }));
    expect(screen.getByRole('textbox', { name: 'Antwort' })).toBeInTheDocument();
    expect(screen.queryByText('22,5 / 30 Punkte')).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Neue Variante üben' }));
    await vi.waitFor(() => expect(nav.goto).toHaveBeenCalledWith('/practice/12'));
  });

  it('shows the error text task as lines', async () => {
    params.taskId = '8';
    mockApi({ 'GET /api/exam-tasks/8': errorTask(), 'GET /api/exam-tasks/8/answers': [] });
    render(Page);
    expect(await screen.findByRole('textbox', { name: 'Zeile 1' })).toBeInTheDocument();
    expect(screen.queryByRole('region', { name: 'Material' })).not.toBeInTheDocument();
    expect(screen.getByText(/Aus der Musterklausur/)).toBeInTheDocument();
  });

  it('says when the task does not exist', async () => {
    const missing = () => json(404, { detail: 'Aufgabe nicht gefunden.' });
    mockApi({ 'GET /api/exam-tasks/7': missing, 'GET /api/exam-tasks/7/answers': missing });
    render(Page);
    expect(await screen.findByText('Aufgabe nicht gefunden.')).toBeInTheDocument();
  });
});
