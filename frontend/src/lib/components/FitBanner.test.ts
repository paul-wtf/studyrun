import { afterEach, describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/svelte';
import userEvent from '@testing-library/user-event';
import FitBanner from './FitBanner.svelte';
import { mockApi } from '#lib/test/mockApi.ts';
import { fit } from '#lib/test/planFixtures.ts';

function show(extra = {}, props: { count?: number; pace?: number; unchecked?: string[] } = {}) {
  const onchange = vi.fn();
  render(FitBanner, { props: { fit: fit(extra), count: props.count ?? 14, pace: props.pace ?? 9.7, unchecked: props.unchecked ?? [], onchange } });
  return onchange;
}

describe('FitBanner', () => {
  afterEach(() => vi.unstubAllGlobals());

  it('says that all exams fit and until when', () => {
    show();
    expect(screen.getByRole('status', { name: 'Passt der Plan?' })).toHaveTextContent('Alle 14 Prüfungen passen bis zum 30.09.2028.');
    expect(screen.queryByRole('button')).not.toBeInTheDocument();
  });

  it('says which subjects were not checked and do not count as fitting', () => {
    show({}, { count: 12, unchecked: ['Marketing', 'Recht'] });
    expect(screen.getByText('Alle 12 Prüfungen passen bis zum 30.09.2028.')).toBeInTheDocument();
    expect(screen.getByText('Nicht geprüft, weil Semesterstart, Termine oder Ergebnis fehlen: Marketing, Recht.')).toBeInTheDocument();
  });

  it('says nothing about unchecked subjects when there are none', () => {
    show();
    expect(screen.queryByText(/Nicht geprüft/)).not.toBeInTheDocument();
  });

  it('uses the singular for exactly one hour', async () => {
    show({ fits: false, missing: ['Statistik'], study_minutes_per_week: 0, needed_minutes_per_week: 60, needed_pace_per_day: 4 });
    expect(screen.getByText(/Mit etwa 1 Stunde pro Woche/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '1 Stunde pro Woche einstellen' })).toBeInTheDocument();
  });

  it('says so when the course end is unknown and marks nothing as fitting', () => {
    show({ course_end: null });
    const banner = screen.getByRole('status', { name: 'Passt der Plan?' });
    expect(banner).toHaveTextContent(/Ohne Lehrgangsende prüft der Plan nicht, ob alle Prüfungen passen/);
    expect(banner).not.toHaveClass('ok');
    expect(banner).not.toHaveClass('bad');
  });

  it('marks a plan that fits until the course end', () => {
    show();
    expect(screen.getByRole('status', { name: 'Passt der Plan?' })).toHaveClass('ok');
  });

  it('blames the order of sittings when less time than set would fit', () => {
    show({ fits: false, missing: ['Statistik'], study_minutes_per_week: 300, needed_minutes_per_week: 180, needed_pace_per_day: 5 });
    expect(
      screen.getByText('Rechnerisch würde es schon mit etwa 3 Stunden pro Woche passen; dein Plan scheitert an der Terminfolge, nicht an der Zeit.')
    ).toBeInTheDocument();
    expect(screen.queryByText(/würde es passen\./)).not.toBeInTheDocument();
    expect(screen.queryByRole('button')).not.toBeInTheDocument();
  });

  it('names the exams that do not fit and the weekly time that would', () => {
    show({
      fits: false,
      missing: ['Statistik', 'Recht', 'Marketing'],
      needed_minutes_per_week: 600,
      needed_pace_per_day: 12.4
    });
    expect(screen.getByText('3 Prüfungen passen nicht bis zum Lehrgangsende (30.09.2028).')).toBeInTheDocument();
    expect(screen.getAllByRole('listitem').map((li) => li.textContent)).toEqual(['Statistik', 'Recht', 'Marketing']);
    expect(screen.getByText(/Mit etwa 10 Stunden pro Woche \(≈ 12,4 neue Fragen pro Tag\) würde es passen\./)).toBeInTheDocument();
  });

  it('uses the singular for one exam and a comma for half hours', () => {
    show({ fits: false, missing: ['Statistik'], needed_minutes_per_week: 450, needed_pace_per_day: 11 });
    expect(screen.getByText('1 Prüfung passt nicht bis zum Lehrgangsende (30.09.2028).')).toBeInTheDocument();
    expect(screen.getByText(/Mit etwa 7,5 Stunden pro Woche/)).toBeInTheDocument();
  });

  it('sets the needed study time and reloads', async () => {
    const onchange = show({ fits: false, missing: ['Statistik'], needed_minutes_per_week: 600, needed_pace_per_day: 12 });
    const { calls } = mockApi({ 'PUT /api/preferences': {} });
    await userEvent.click(screen.getByRole('button', { name: '10 Stunden pro Woche einstellen' }));
    await vi.waitFor(() => expect(onchange).toHaveBeenCalled());
    expect(calls).toEqual([{ method: 'PUT', path: '/api/preferences', body: { study_minutes_per_week: 600 } }]);
  });

  it('shows the server message when the time cannot be set', async () => {
    show({ fits: false, missing: ['Statistik'], needed_minutes_per_week: 600, needed_pace_per_day: 12 });
    mockApi({
      'PUT /api/preferences': new Response(JSON.stringify({ detail: 'Nein.' }), { status: 422, headers: { 'content-type': 'application/json' } })
    });
    await userEvent.click(screen.getByRole('button', { name: '10 Stunden pro Woche einstellen' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Nein.');
  });

  it('says that the extra time has to be studied when the plan runs on the measured pace', () => {
    show(
      { fits: false, missing: ['Statistik'], needed_minutes_per_week: 600, needed_pace_per_day: 12.4, uses_measured_pace: true },
      { pace: 3.5 }
    );
    expect(screen.getByText(/Der Plan rechnet mit deinem gemessenen Tempo/)).toBeInTheDocument();
    expect(screen.getByText(/Mehr Lernzeit ändert den Plan erst, wenn du sie auch lernst\./)).toBeInTheDocument();
    expect(screen.getByText(/Dein Tempo bisher: 3,5 pro Tag, nötig: 12,4\./)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '10 Stunden pro Woche einstellen' })).toBeInTheDocument();
  });

  it('offers no button once the set time would carry the needed pace', () => {
    show(
      { fits: false, missing: ['Statistik'], study_minutes_per_week: 600, needed_minutes_per_week: 600, needed_pace_per_day: 12.4, uses_measured_pace: true },
      { pace: 3.5 }
    );
    expect(screen.getByText(/Mit etwa 10 Stunden pro Woche \(≈ 12,4 neue Fragen pro Tag\) würde es passen\./)).toBeInTheDocument();
    expect(screen.getByText(/Deine Lernzeit reicht dafür, wenn du sie auch lernst\./)).toBeInTheDocument();
    expect(screen.getByText(/Dein Tempo bisher: 3,5 pro Tag, nötig: 12,4\./)).toBeInTheDocument();
    expect(screen.queryByText(/Mehr Lernzeit/)).not.toBeInTheDocument();
    expect(screen.queryByRole('button')).not.toBeInTheDocument();
  });

  it('names the measured pace even when no study time would help', () => {
    show({ fits: false, missing: ['Statistik'], uses_measured_pace: true }, { pace: 3.5 });
    expect(screen.getByText(/Der Plan rechnet mit deinem gemessenen Tempo/)).toBeInTheDocument();
    expect(screen.queryByText(/nötig:/)).not.toBeInTheDocument();
  });

  it('leaves the measured pace to the page while everything fits', () => {
    show({ uses_measured_pace: true });
    expect(screen.queryByText(/gemessenen Tempo/)).not.toBeInTheDocument();
  });

  it('stays quiet about the measured pace when the plan follows the study time', () => {
    show({ fits: false, missing: ['Statistik'], needed_minutes_per_week: 600, needed_pace_per_day: 12.4 });
    expect(screen.queryByText(/gemessenen Tempo/)).not.toBeInTheDocument();
  });

  it('admits that even 50 hours would not do', () => {
    show({ fits: false, missing: ['Statistik'] });
    expect(screen.getByText(/Auch mit 50 Stunden pro Woche passt es nicht/)).toBeInTheDocument();
    expect(screen.queryByRole('button')).not.toBeInTheDocument();
  });

  it('lists attempts after the course end separately and offers no time for them', () => {
    show({ fits: false, late_attempts: ['Recht', 'Marketing'] });
    expect(screen.getByText('Nicht alles passt zum Lehrgangsende (30.09.2028).')).toBeInTheDocument();
    expect(screen.getByText('Nach dem Lehrgangsende geplant oder angemeldet: Recht, Marketing – Termin ändern.')).toBeInTheDocument();
    expect(screen.queryByText(/Auch mit 50 Stunden/)).not.toBeInTheDocument();
    expect(screen.queryByRole('button')).not.toBeInTheDocument();
  });

  it('shows both lists when exams are missing and an attempt is late', () => {
    show({ fits: false, missing: ['Statistik'], late_attempts: ['Recht'], needed_minutes_per_week: 600, needed_pace_per_day: 12 });
    expect(screen.getByText('1 Prüfung passt nicht bis zum Lehrgangsende (30.09.2028).')).toBeInTheDocument();
    expect(screen.getByText('Nach dem Lehrgangsende geplant oder angemeldet: Recht – Termin ändern.')).toBeInTheDocument();
  });
});
