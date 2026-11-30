import { afterEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/svelte';
import userEvent from '@testing-library/user-event';
import SubjectSettings from './SubjectSettings.svelte';
import { mockApi } from '#lib/test/mockApi.ts';
import { subject } from '#lib/test/planFixtures.ts';

describe('SubjectSettings', () => {
  afterEach(() => vi.unstubAllGlobals());

  it('saves the not-before date and the pass mark', async () => {
    const onchange = vi.fn();
    const { calls } = mockApi({ 'PATCH /api/subjects/1': subject() });
    render(SubjectSettings, { subject: subject(), onchange });
    await fireEvent.input(screen.getByLabelText('Nicht vor'), { target: { value: '2027-02-01' } });
    await userEvent.clear(screen.getByLabelText('Bestehensgrenze Bosskampf (%)'));
    await userEvent.type(screen.getByLabelText('Bestehensgrenze Bosskampf (%)'), '60');
    await userEvent.click(screen.getByRole('button', { name: 'Speichern' }));
    await vi.waitFor(() => expect(onchange).toHaveBeenCalled());
    expect(calls[0]).toMatchObject({ method: 'PATCH', path: '/api/subjects/1', body: { not_before: '2027-02-01', pass_mark: 60 } });
  });

  it('clears the not-before date', async () => {
    const { calls } = mockApi({ 'PATCH /api/subjects/1': subject() });
    render(SubjectSettings, { subject: subject({ not_before: '2027-02-01' }), onchange: vi.fn() });
    await fireEvent.input(screen.getByLabelText('Nicht vor'), { target: { value: '' } });
    await userEvent.click(screen.getByRole('button', { name: 'Speichern' }));
    await vi.waitFor(() => expect(calls).toHaveLength(1));
    expect(calls[0].body).toEqual({ not_before: null, pass_mark: 50, expected_booklets: null });
  });

  it('shows the effective default as the placeholder of the expected booklets', () => {
    render(SubjectSettings, { subject: subject({ effective_expected_booklets: 3 }), onchange: vi.fn() });
    const field = screen.getByLabelText('Erwartete Hefte');
    expect(field).toHaveValue(null);
    expect(field).toHaveAttribute('placeholder', '3');
  });

  it('saves the expected number of booklets', async () => {
    const { calls } = mockApi({ 'PATCH /api/subjects/1': subject() });
    render(SubjectSettings, { subject: subject(), onchange: vi.fn() });
    await userEvent.type(screen.getByLabelText('Erwartete Hefte'), '4');
    await userEvent.click(screen.getByRole('button', { name: 'Speichern' }));
    await vi.waitFor(() => expect(calls).toHaveLength(1));
    expect(calls[0].body).toEqual({ not_before: null, pass_mark: 50, expected_booklets: 4 });
  });

  it('clears the expected booklets back to the default', async () => {
    const { calls } = mockApi({ 'PATCH /api/subjects/1': subject() });
    render(SubjectSettings, { subject: subject({ expected_booklets: 4 }), onchange: vi.fn() });
    expect(screen.getByLabelText('Erwartete Hefte')).toHaveValue(4);
    await userEvent.clear(screen.getByLabelText('Erwartete Hefte'));
    await userEvent.click(screen.getByRole('button', { name: 'Speichern' }));
    await vi.waitFor(() => expect(calls).toHaveLength(1));
    expect(calls[0].body).toMatchObject({ expected_booklets: null });
  });

  it('refuses a number of booklets outside 1 to 20', async () => {
    render(SubjectSettings, { subject: subject(), onchange: vi.fn() });
    await userEvent.type(screen.getByLabelText('Erwartete Hefte'), '21');
    expect(screen.getByRole('button', { name: 'Speichern' })).toBeDisabled();
  });
});
