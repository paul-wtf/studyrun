import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/svelte';
import userEvent from '@testing-library/user-event';
import StudyTime from './StudyTime.svelte';
import { mockApi } from '#lib/test/mockApi.ts';

const PREFS = {
  study_minutes_per_week: 360,
  study_days_per_week: 4,
  new_per_study_day: 17,
  pace_per_day: 9.7,
  course_end: null,
  effective_course_end: '2028-09-30'
};

describe('StudyTime', () => {
  it('shows the setting in hours and the derived pace', () => {
    render(StudyTime, { props: { preferences: PREFS, onchange: vi.fn() } });
    expect(screen.getByLabelText('Lernzeit pro Woche (Stunden)')).toHaveValue(6);
    expect(screen.getByLabelText('Lerntage pro Woche')).toHaveValue(4);
    expect(screen.getByText('Ziel: ≈ 17 neue Fragen pro Lerntag, Tempo 9,7 pro Tag')).toBeInTheDocument();
  });

  it('rounds the shown hours to two decimals', () => {
    render(StudyTime, { props: { preferences: { ...PREFS, study_minutes_per_week: 100 }, onchange: vi.fn() } });
    expect(screen.getByLabelText('Lernzeit pro Woche (Stunden)')).toHaveValue(1.67);
  });

  it('sends the hours as minutes and tells the page to reload', async () => {
    const onchange = vi.fn();
    const { calls } = mockApi({ 'PUT /api/preferences': { ...PREFS, study_minutes_per_week: 450, new_per_study_day: 21 } });
    render(StudyTime, { props: { preferences: PREFS, onchange } });
    const hours = screen.getByLabelText('Lernzeit pro Woche (Stunden)');
    await userEvent.clear(hours);
    await userEvent.type(hours, '7.5');
    await userEvent.click(screen.getByRole('button', { name: 'Speichern' }));
    await vi.waitFor(() => expect(onchange).toHaveBeenCalled());
    expect(calls).toEqual([{ method: 'PUT', path: '/api/preferences', body: { study_minutes_per_week: 450, study_days_per_week: 4 } }]);
  });

  it('sends a changed number of study days', async () => {
    const { calls } = mockApi({ 'PUT /api/preferences': PREFS });
    render(StudyTime, { props: { preferences: PREFS, onchange: vi.fn() } });
    const days = screen.getByLabelText('Lerntage pro Woche');
    await userEvent.clear(days);
    await userEvent.type(days, '6');
    await userEvent.click(screen.getByRole('button', { name: 'Speichern' }));
    await vi.waitFor(() => expect(calls).toHaveLength(1));
    expect(calls[0].body).toEqual({ study_minutes_per_week: 360, study_days_per_week: 6 });
  });

  it('keeps the draft and shows the server message when saving fails', async () => {
    const onchange = vi.fn();
    mockApi({
      'PUT /api/preferences': new Response(JSON.stringify({ detail: 'Die Lernzeit muss zwischen 60 und 3000 Minuten liegen.' }), {
        status: 422,
        headers: { 'content-type': 'application/json' }
      })
    });
    render(StudyTime, { props: { preferences: PREFS, onchange } });
    const hours = screen.getByLabelText('Lernzeit pro Woche (Stunden)');
    await userEvent.clear(hours);
    await userEvent.type(hours, '8');
    await userEvent.click(screen.getByRole('button', { name: 'Speichern' }));
    expect(await screen.findByText('Die Lernzeit muss zwischen 60 und 3000 Minuten liegen.')).toBeInTheDocument();
    expect(hours).toHaveValue(8);
    expect(onchange).not.toHaveBeenCalled();
  });

  it('announces a failed save as an alert', async () => {
    mockApi({ 'PUT /api/preferences': new Response(JSON.stringify({ detail: 'Nein.' }), { status: 422, headers: { 'content-type': 'application/json' } }) });
    render(StudyTime, { props: { preferences: PREFS, onchange: vi.fn() } });
    const hours = screen.getByLabelText('Lernzeit pro Woche (Stunden)');
    await userEvent.clear(hours);
    await userEvent.type(hours, '8');
    await userEvent.click(screen.getByRole('button', { name: 'Speichern' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Nein.');
  });

  it('saves changed days even when the stored minutes are not a half hour', async () => {
    const odd = { ...PREFS, study_minutes_per_week: 100 };
    const { calls } = mockApi({ 'PUT /api/preferences': odd });
    render(StudyTime, { props: { preferences: odd, onchange: vi.fn() } });
    const days = screen.getByLabelText('Lerntage pro Woche');
    await userEvent.clear(days);
    await userEvent.type(days, '5');
    await userEvent.click(screen.getByRole('button', { name: 'Speichern' }));
    await vi.waitFor(() => expect(calls).toHaveLength(1));
    expect(calls[0].body).toEqual({ study_minutes_per_week: 100, study_days_per_week: 5 });
  });

  it('shows the course end and the default behind it', () => {
    render(StudyTime, { props: { preferences: { ...PREFS, course_end: '2028-06-30', effective_course_end: '2028-06-30' }, onchange: vi.fn() } });
    expect(screen.getByLabelText('Lehrgangsende')).toHaveValue('2028-06-30');
    expect(screen.getByText(/Leer lassen für die Voreinstellung aus den Semesterstarts/)).toBeInTheDocument();
  });

  it('leaves the field empty and names the default while none is set', () => {
    render(StudyTime, { props: { preferences: PREFS, onchange: vi.fn() } });
    expect(screen.getByLabelText('Lehrgangsende')).toHaveValue('');
    expect(screen.getByText(/Voreinstellung aus den Semesterstarts: 30\.09\.2028/)).toBeInTheDocument();
  });

  it('asks for semester starts when there is no course end to default to', () => {
    render(StudyTime, { props: { preferences: { ...PREFS, effective_course_end: null }, onchange: vi.fn() } });
    expect(screen.getByText(/Kein Lehrgangsende bekannt/)).toBeInTheDocument();
  });

  it('offers a course end from tomorrow up to ten years ahead', () => {
    vi.useFakeTimers({ now: new Date('2026-11-24T10:00:00Z'), toFake: ['Date'] });
    try {
      render(StudyTime, { props: { preferences: PREFS, onchange: vi.fn() } });
      expect(screen.getByLabelText('Lehrgangsende')).toHaveAttribute('min', '2026-11-25');
      expect(screen.getByLabelText('Lehrgangsende')).toHaveAttribute('max', '2036-11-24');
    } finally {
      vi.useRealTimers();
    }
  });

  it('sends a changed course end next to the study time', async () => {
    const { calls } = mockApi({ 'PUT /api/preferences': PREFS });
    render(StudyTime, { props: { preferences: PREFS, onchange: vi.fn() } });
    await fireEvent.input(screen.getByLabelText('Lehrgangsende'), { target: { value: '2028-06-30' } });
    await userEvent.click(screen.getByRole('button', { name: 'Speichern' }));
    await vi.waitFor(() => expect(calls).toHaveLength(1));
    expect(calls[0].body).toEqual({ study_minutes_per_week: 360, study_days_per_week: 4, course_end: '2028-06-30' });
  });

  it('clears a set course end back to the default', async () => {
    const { calls } = mockApi({ 'PUT /api/preferences': PREFS });
    render(StudyTime, { props: { preferences: { ...PREFS, course_end: '2028-06-30' }, onchange: vi.fn() } });
    await fireEvent.input(screen.getByLabelText('Lehrgangsende'), { target: { value: '' } });
    await userEvent.click(screen.getByRole('button', { name: 'Speichern' }));
    await vi.waitFor(() => expect(calls).toHaveLength(1));
    expect(calls[0].body).toMatchObject({ course_end: null });
  });

  it('disables saving while nothing changed', async () => {
    render(StudyTime, { props: { preferences: PREFS, onchange: vi.fn() } });
    expect(screen.getByRole('button', { name: 'Speichern' })).toBeDisabled();
    await userEvent.type(screen.getByLabelText('Lernzeit pro Woche (Stunden)'), '5');
    expect(screen.getByRole('button', { name: 'Speichern' })).toBeEnabled();
  });
});
