import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, within } from '@testing-library/svelte';
import userEvent from '@testing-library/user-event';
import Page from './+page.svelte';
import { mockApi } from '#lib/test/mockApi.ts';
import { CONFLICTS, fit, planEntry, subject } from '#lib/test/planFixtures.ts';

const SUBJECTS = [
  subject({ sittings: ['2026-12-06', '2027-01-31', '2027-03-14'] }),
  subject({ id: 2, name: 'Statistik', sittings: ['2027-01-31', '2027-02-28'] })
];
const PLAN = {
  entries: [
    planEntry({ state: 'open', sitting: '2027-01-31', register_by: '2027-01-10', study_from: '2026-11-24', study_until: '2027-01-02' }),
    planEntry({ subject_id: 2, subject_name: 'Statistik', state: 'registered', sitting: '2027-02-28', study_from: '2027-01-02', study_until: '2027-02-20' })
  ],
  conflicts: CONFLICTS.slice(0, 2),
  order: [1, 2],
  pace_per_day: 3.5,
  fit: fit()
};
const PROGRESS = { week: { days: [], goal: 4, done_count: 0 }, subjects: [{ subject_id: 1, introduced: 0.4, solid: 0.1 }, { subject_id: 2, introduced: 0, solid: 0 }] };

const PREFS = { study_minutes_per_week: 360, study_days_per_week: 4, new_per_study_day: 17, pace_per_day: 9.7 };

describe('plan page', () => {
  beforeEach(() => vi.useFakeTimers({ now: new Date('2026-11-24T10:00:00Z'), toFake: ['Date'] }));
  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });

  it('puts the conflicts on top, then the timeline and a card per subject in study order', async () => {
    mockApi({ 'GET /api/plan': PLAN, 'GET /api/subjects': SUBJECTS, 'GET /api/progress': PROGRESS, 'GET /api/preferences': PREFS });
    render(Page);
    const conflicts = await screen.findByRole('region', { name: 'Konflikte' });
    const timeline = screen.getByRole('region', { name: 'Termine' });
    expect(conflicts.compareDocumentPosition(timeline) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(screen.getAllByRole('article').map((a) => a.getAttribute('aria-label'))).toEqual(['Rechnungswesen', 'Statistik']);
    expect(screen.getByText(/3,5 neue Fragen pro Tag\./)).toBeInTheDocument();
  });

  it('says so when the plan uses the measured pace instead of the study time', async () => {
    mockApi({
      'GET /api/plan': { ...PLAN, fit: fit({ uses_measured_pace: true }) },
      'GET /api/subjects': SUBJECTS,
      'GET /api/progress': PROGRESS,
      'GET /api/preferences': PREFS
    });
    render(Page);
    expect(await screen.findByText(/Der Plan rechnet mit deinem gemessenen Tempo/)).toBeInTheDocument();
  });

  it('stays quiet about the pace source when the plan follows the study time', async () => {
    mockApi({ 'GET /api/plan': { ...PLAN, pace_per_day: 9.7 }, 'GET /api/subjects': SUBJECTS, 'GET /api/progress': PROGRESS, 'GET /api/preferences': PREFS });
    render(Page);
    await screen.findByText(/9,7 neue Fragen pro Tag\./);
    expect(screen.queryByText(/gemessenen Tempo/)).not.toBeInTheDocument();
  });

  it('puts the fit banner first and says that everything fits', async () => {
    mockApi({ 'GET /api/plan': PLAN, 'GET /api/subjects': SUBJECTS, 'GET /api/progress': PROGRESS, 'GET /api/preferences': PREFS });
    render(Page);
    const banner = await screen.findByRole('status', { name: 'Passt der Plan?' });
    expect(banner).toHaveTextContent('Alle 2 Prüfungen passen bis zum 30.09.2028.');
    const conflicts = screen.getByRole('region', { name: 'Konflikte' });
    expect(banner.compareDocumentPosition(conflicts) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it('does not count a passed subject among the exams that have to fit', async () => {
    const entries = [...PLAN.entries, planEntry({ subject_id: 3, subject_name: 'Alt', state: 'passed', sitting: '2026-06-14' })];
    mockApi({
      'GET /api/plan': { ...PLAN, entries },
      'GET /api/subjects': [...SUBJECTS, subject({ id: 3, name: 'Alt', sittings: [] })],
      'GET /api/progress': PROGRESS,
      'GET /api/preferences': PREFS
    });
    render(Page);
    expect(await screen.findByText('Alle 2 Prüfungen passen bis zum 30.09.2028.')).toBeInTheDocument();
  });

  it('counts only the subjects the planner checked and names the others', async () => {
    const entries = [
      ...PLAN.entries,
      planEntry({ subject_id: 3, subject_name: 'Offen', state: 'not_plannable' }),
      planEntry({ subject_id: 4, subject_name: 'Termine', state: 'sittings_pending' }),
      planEntry({ subject_id: 5, subject_name: 'Ergebnis', state: 'needs_result', sitting: '2026-11-08' })
    ];
    mockApi({
      'GET /api/plan': { ...PLAN, entries },
      'GET /api/subjects': [...SUBJECTS, subject({ id: 3, name: 'Offen', sittings: [] }), subject({ id: 4, name: 'Termine', sittings: [] }), subject({ id: 5, name: 'Ergebnis', sittings: [] })],
      'GET /api/progress': PROGRESS,
      'GET /api/preferences': PREFS
    });
    render(Page);
    expect(await screen.findByText('Alle 2 Prüfungen passen bis zum 30.09.2028.')).toBeInTheDocument();
    expect(screen.getByText(/Nicht geprüft, weil Semesterstart, Termine oder Ergebnis fehlen: Offen, Termine, Ergebnis\./)).toBeInTheDocument();
  });

  it('tells which exams do not fit, sets the needed study time and reloads', async () => {
    let saved = false;
    const notFitting = fit({ fits: false, missing: ['Statistik'], needed_minutes_per_week: 600, needed_pace_per_day: 12.4 });
    const { calls } = mockApi({
      'GET /api/plan': () => ({ ...PLAN, fit: saved ? fit() : notFitting }),
      'GET /api/subjects': SUBJECTS,
      'GET /api/progress': PROGRESS,
      'GET /api/preferences': PREFS,
      'PUT /api/preferences': () => {
        saved = true;
        return PREFS;
      }
    });
    render(Page);
    expect(await screen.findByText('1 Prüfung passt nicht bis zum Lehrgangsende (30.09.2028).')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: '10 Stunden pro Woche einstellen' }));
    expect(await screen.findByText('Alle 2 Prüfungen passen bis zum 30.09.2028.')).toBeInTheDocument();
    expect(calls.find((c) => c.method === 'PUT')?.body).toEqual({ study_minutes_per_week: 600 });
    expect(calls.filter((c) => c.path === '/api/plan')).toHaveLength(2);
  });

  it('explains the measured pace once when exams do not fit', async () => {
    mockApi({
      'GET /api/plan': { ...PLAN, fit: fit({ fits: false, missing: ['Statistik'], needed_minutes_per_week: 600, needed_pace_per_day: 12.4, uses_measured_pace: true }) },
      'GET /api/subjects': SUBJECTS,
      'GET /api/progress': PROGRESS,
      'GET /api/preferences': PREFS
    });
    render(Page);
    await screen.findByRole('status', { name: 'Passt der Plan?' });
    expect(screen.getAllByText(/gemessenen Tempo/)).toHaveLength(1);
  });

  it('keeps the course end in the study time card', async () => {
    mockApi({ 'GET /api/plan': PLAN, 'GET /api/subjects': SUBJECTS, 'GET /api/progress': PROGRESS, 'GET /api/preferences': { ...PREFS, course_end: null, effective_course_end: '2028-09-30' } });
    render(Page);
    const setting = await screen.findByRole('region', { name: 'Lernzeit' });
    expect(within(setting).getByLabelText('Lehrgangsende')).toBeInTheDocument();
  });

  it('shows the coming sittings by month with the subjects and which one is taken', async () => {
    mockApi({ 'GET /api/plan': PLAN, 'GET /api/subjects': SUBJECTS, 'GET /api/progress': PROGRESS, 'GET /api/preferences': PREFS });
    render(Page);
    const timeline = await screen.findByRole('region', { name: 'Termine' });
    const months = within(timeline).getAllByRole('heading', { level: 3 }).map((h) => h.textContent);
    expect(months).toEqual(['Dezember 2026', 'Januar 2027', 'Februar 2027', 'März 2027']);
    const jan = within(timeline).getByRole('listitem', { name: '31.01.2027' });
    expect(within(jan).getByText('Rechnungswesen')).toBeInTheDocument();
    expect(within(jan).getByText('Statistik')).toBeInTheDocument();
    expect(within(jan).getByText('Vorschlag')).toBeInTheDocument();
    const feb = within(timeline).getByRole('listitem', { name: '28.02.2027' });
    expect(within(feb).getByText('Angemeldet')).toBeInTheDocument();
  });

  it('reloads the plan after a registration', async () => {
    const { calls } = mockApi({
      'GET /api/plan': PLAN,
      'GET /api/subjects': SUBJECTS,
      'GET /api/progress': PROGRESS, 'GET /api/preferences': PREFS,
      'POST /api/subjects/1/attempts': { id: 1, sitting: '2027-01-31', status: 'registered' }
    });
    render(Page);
    const card = await screen.findByRole('article', { name: 'Rechnungswesen' });
    await userEvent.click(within(card).getByRole('button', { name: 'Angemeldet' }));
    await vi.waitFor(() => expect(calls.filter((c) => c.path === '/api/plan')).toHaveLength(2));
  });

  it('shows the study time setting above the timeline', async () => {
    mockApi({ 'GET /api/plan': PLAN, 'GET /api/subjects': SUBJECTS, 'GET /api/progress': PROGRESS, 'GET /api/preferences': PREFS });
    render(Page);
    const setting = await screen.findByRole('region', { name: 'Lernzeit' });
    const timeline = screen.getByRole('region', { name: 'Termine' });
    expect(within(setting).getByLabelText('Lernzeit pro Woche (Stunden)')).toHaveValue(6);
    expect(within(setting).getByText(/≈ 17 neue Fragen pro Lerntag/)).toBeInTheDocument();
    expect(setting.compareDocumentPosition(timeline) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it('still shows the plan without the study time card when the preferences fail to load', async () => {
    mockApi({
      'GET /api/plan': PLAN,
      'GET /api/subjects': SUBJECTS,
      'GET /api/progress': PROGRESS,
      'GET /api/preferences': new Response(JSON.stringify({ detail: 'kaputt' }), { status: 500, headers: { 'content-type': 'application/json' } })
    });
    render(Page);
    expect(await screen.findByRole('region', { name: 'Termine' })).toBeInTheDocument();
    expect(screen.queryByRole('region', { name: 'Lernzeit' })).not.toBeInTheDocument();
    expect(screen.queryByText('kaputt')).not.toBeInTheDocument();
  });

  it('saves the study time and reloads the plan with the new pace', async () => {
    let saved = false;
    const { calls } = mockApi({
      'GET /api/plan': () => ({ ...PLAN, pace_per_day: saved ? 12.5 : 3.5 }),
      'GET /api/subjects': SUBJECTS,
      'GET /api/progress': PROGRESS,
      'GET /api/preferences': () => (saved ? { ...PREFS, study_minutes_per_week: 480, new_per_study_day: 23, pace_per_day: 12.5 } : PREFS),
      'PUT /api/preferences': () => {
        saved = true;
        return { ...PREFS, study_minutes_per_week: 480, new_per_study_day: 23, pace_per_day: 12.5 };
      }
    });
    render(Page);
    const hours = await screen.findByLabelText('Lernzeit pro Woche (Stunden)');
    await userEvent.clear(hours);
    await userEvent.type(hours, '8');
    await userEvent.click(screen.getByRole('button', { name: 'Speichern' }));
    expect(await screen.findByText(/12,5 neue Fragen pro Tag\./)).toBeInTheDocument();
    expect(calls.find((c) => c.method === 'PUT')?.body).toEqual({ study_minutes_per_week: 480, study_days_per_week: 4 });
    expect(calls.filter((c) => c.path === '/api/plan')).toHaveLength(2);
    expect(screen.getByText(/≈ 23 neue Fragen pro Lerntag, Tempo 12,5 pro Tag/)).toBeInTheDocument();
  });

  it('invites an import when there are no subjects', async () => {
    mockApi({ 'GET /api/plan': { entries: [], conflicts: [], order: [], pace_per_day: 4 }, 'GET /api/subjects': [], 'GET /api/progress': PROGRESS, 'GET /api/preferences': PREFS });
    render(Page);
    expect(await screen.findByRole('link', { name: 'Prüfungsplan importieren' })).toHaveAttribute('href', '/subjects');
  });

  it('lists subjects outside the study order with open results first and passed ones last', async () => {
    const extra = [
      subject({ id: 3, name: 'Alt', sittings: [] }),
      subject({ id: 4, name: 'Offen', sittings: [] })
    ];
    mockApi({
      'GET /api/plan': {
        ...PLAN,
        conflicts: [],
        entries: [
          ...PLAN.entries,
          planEntry({ subject_id: 3, subject_name: 'Alt', state: 'passed', sitting: '2026-06-14' }),
          planEntry({ subject_id: 4, subject_name: 'Offen', state: 'needs_result', sitting: '2026-11-08' })
        ]
      },
      'GET /api/subjects': [...SUBJECTS, ...extra],
      'GET /api/progress': PROGRESS, 'GET /api/preferences': PREFS
    });
    render(Page);
    await screen.findByRole('region', { name: 'Termine' });
    expect(screen.getAllByRole('article').map((a) => a.getAttribute('aria-label'))).toEqual(['Rechnungswesen', 'Statistik', 'Offen', 'Alt']);
  });
});
