import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, within } from '@testing-library/svelte';
import userEvent from '@testing-library/user-event';
import { mockApi } from '#lib/test/mockApi.ts';
import { errorTask, writtenTask } from '#lib/test/examFixtures.ts';

vi.mock('#lib/images.ts', () => {
  class PhotoError extends Error {}
  return {
    PhotoError,
    preparePhoto: vi.fn(async (file: File) => {
      if (file.name === 'riesig.jpg') throw new PhotoError('riesig.jpg ist auch verkleinert größer als 3 MB.');
      return { page: new Blob([`klein:${file.name}`], { type: 'image/jpeg' }), thumb: new Blob(['t'], { type: 'image/jpeg' }) };
    })
  };
});

import ExamAnswerForm from './ExamAnswerForm.svelte';

const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json' } });
const photo = (name: string) => new File(['x'], name, { type: 'image/jpeg' });

async function sentForm(fetchMock: ReturnType<typeof mockApi>['fetchMock']): Promise<FormData> {
  await vi.waitFor(() => expect(fetchMock).toHaveBeenCalled());
  return (fetchMock.mock.calls[0][1] as RequestInit).body as FormData;
}

const readBlob = (blob: Blob) =>
  new Promise<string>((done) => {
    const reader = new FileReader();
    reader.onload = () => done(String(reader.result));
    reader.readAsText(blob);
  });

describe('ExamAnswerForm', () => {
  let n = 0;
  beforeEach(() => {
    n = 0;
    URL.createObjectURL = vi.fn(() => `blob:seite-${++n}`);
    URL.revokeObjectURL = vi.fn();
  });
  afterEach(() => vi.unstubAllGlobals());

  it('sends a typed answer as JSON', async () => {
    const onsubmitted = vi.fn();
    const { calls } = mockApi({ 'POST /api/exam-tasks/7/answers': () => json(202, { id: 50, status: 'submitted' }) });
    render(ExamAnswerForm, { task: writtenTask(), onsubmitted });
    const send = screen.getByRole('button', { name: 'Abgeben' });
    expect(send).toBeDisabled();
    await userEvent.type(screen.getByRole('textbox', { name: 'Antwort' }), 'Am Samstag fand das Fest statt.');
    await userEvent.click(send);
    await vi.waitFor(() => expect(onsubmitted).toHaveBeenCalledWith({ id: 50, status: 'submitted' }));
    expect(calls[0].body).toEqual({ text: 'Am Samstag fand das Fest statt.' });
  });

  it('downscales photos, lets the pages be reordered and removed and uploads them in order', async () => {
    const onsubmitted = vi.fn();
    const { fetchMock } = mockApi({ 'POST /api/exam-tasks/7/answers': () => json(202, { id: 51, status: 'submitted' }) });
    render(ExamAnswerForm, { task: writtenTask(), onsubmitted });
    await userEvent.upload(screen.getByLabelText('Fotos hinzufügen'), [photo('a.jpg'), photo('b.jpg'), photo('c.jpg')]);
    const pages = await screen.findByRole('list', { name: 'Seiten' });
    await vi.waitFor(() => expect(within(pages).getAllByRole('listitem')).toHaveLength(3));
    expect(within(pages).getAllByRole('img').map((i) => i.getAttribute('alt'))).toEqual(['Seite 1', 'Seite 2', 'Seite 3']);
    await userEvent.click(screen.getByRole('button', { name: 'Seite 3 nach vorn' }));
    await userEvent.click(screen.getByRole('button', { name: 'Seite 1 entfernen' }));
    expect(URL.revokeObjectURL).toHaveBeenCalledWith('blob:seite-1');
    await userEvent.click(screen.getByRole('button', { name: 'Abgeben' }));
    const form = await sentForm(fetchMock);
    const images = form.getAll('images') as Blob[];
    expect(await Promise.all(images.map(readBlob))).toEqual(['klein:c.jpg', 'klein:b.jpg']);
    expect(form.get('text')).toBe('');
    await vi.waitFor(() => expect(onsubmitted).toHaveBeenCalled());
  });

  it('stops at ten pages', async () => {
    render(ExamAnswerForm, { task: writtenTask(), onsubmitted: vi.fn() });
    const many = Array.from({ length: 11 }, (_, i) => photo(`p${i}.jpg`));
    await userEvent.upload(screen.getByLabelText('Fotos hinzufügen'), many);
    expect(await screen.findByText('Höchstens 10 Seiten pro Antwort.')).toBeInTheDocument();
    await vi.waitFor(() => expect(within(screen.getByRole('list', { name: 'Seiten' })).getAllByRole('listitem')).toHaveLength(10));
  });

  it('says which photo stays too large after shrinking and keeps the others', async () => {
    render(ExamAnswerForm, { task: writtenTask(), onsubmitted: vi.fn() });
    await userEvent.upload(screen.getByLabelText('Fotos hinzufügen'), [photo('a.jpg'), photo('riesig.jpg')]);
    expect(await screen.findByText('riesig.jpg ist auch verkleinert größer als 3 MB.')).toBeInTheDocument();
    expect(within(screen.getByRole('list', { name: 'Seiten' })).getAllByRole('listitem')).toHaveLength(1);
  });

  it('shows why the server refused the answer', async () => {
    mockApi({ 'POST /api/exam-tasks/7/answers': () => json(413, { detail: 'Seite 2: Die Datei ist zu groß (höchstens 3 MB).' }) });
    const onsubmitted = vi.fn();
    render(ExamAnswerForm, { task: writtenTask(), onsubmitted });
    await userEvent.type(screen.getByRole('textbox', { name: 'Antwort' }), 'Text');
    await userEvent.click(screen.getByRole('button', { name: 'Abgeben' }));
    expect(await screen.findByText('Seite 2: Die Datei ist zu groß (höchstens 3 MB).')).toBeInTheDocument();
    expect(onsubmitted).not.toHaveBeenCalled();
  });

  it('answers an error text line by line with the error count per line and no photos', async () => {
    const onsubmitted = vi.fn();
    const { calls } = mockApi({ 'POST /api/exam-tasks/8/answers': () => json(202, { id: 52, status: 'submitted' }) });
    render(ExamAnswerForm, { task: errorTask(), onsubmitted });
    const first = screen.getByRole('textbox', { name: 'Zeile 1' });
    expect(first).toHaveValue('Der Verein hatte vieleicht zu wenig Stühle.');
    expect(screen.getByRole('textbox', { name: 'Zeile 2' })).toHaveValue('Alle Gäste waren zufrieden.');
    expect(screen.getByText('1 Fehler')).toBeInTheDocument();
    expect(screen.getByText('fehlerfrei')).toBeInTheDocument();
    expect(screen.queryByLabelText('Fotos hinzufügen')).not.toBeInTheDocument();
    await userEvent.clear(first);
    await userEvent.type(first, 'Der Verein hatte vielleicht zu wenig Stühle.');
    await userEvent.click(screen.getByRole('button', { name: 'Abgeben' }));
    await vi.waitFor(() => expect(onsubmitted).toHaveBeenCalled());
    expect(calls[0].body).toEqual({ lines: ['Der Verein hatte vielleicht zu wenig Stühle.', 'Alle Gäste waren zufrieden.'] });
  });

  it('takes only photos when typing is over', async () => {
    const onsubmitted = vi.fn();
    const { fetchMock } = mockApi({ 'POST /api/exam-tasks/7/answers': () => json(202, { id: 53, status: 'submitted' }) });
    render(ExamAnswerForm, { task: writtenTask(), onsubmitted, photosOnly: true });
    expect(screen.queryByRole('textbox', { name: 'Antwort' })).not.toBeInTheDocument();
    const send = screen.getByRole('button', { name: 'Fotos abgeben' });
    expect(send).toBeDisabled();
    await userEvent.upload(screen.getByLabelText('Fotos hinzufügen'), [photo('a.jpg')]);
    await vi.waitFor(() => expect(send).toBeEnabled());
    await userEvent.click(send);
    const form = await sentForm(fetchMock);
    expect(form.getAll('images')).toHaveLength(1);
    expect(form.has('text')).toBe(false);
  });

  it('sends the typed draft along with the photos once typing is over', async () => {
    const onsubmitted = vi.fn();
    const { fetchMock } = mockApi({ 'POST /api/exam-tasks/7/answers': () => json(202, { id: 54, status: 'submitted' }) });
    const { rerender } = render(ExamAnswerForm, { task: writtenTask(), onsubmitted });
    await userEvent.type(screen.getByRole('textbox', { name: 'Antwort' }), 'Erster Absatz.');
    await rerender({ task: writtenTask(), onsubmitted, photosOnly: true });
    expect(screen.queryByRole('textbox', { name: 'Antwort' })).not.toBeInTheDocument();
    expect(screen.getByText('Dein getippter Entwurf wird mit den Fotos abgegeben.')).toBeInTheDocument();
    const send = screen.getByRole('button', { name: 'Fotos abgeben' });
    expect(send).toBeDisabled();
    await userEvent.upload(screen.getByLabelText('Fotos hinzufügen'), [photo('a.jpg')]);
    await vi.waitFor(() => expect(send).toBeEnabled());
    await userEvent.click(send);
    const form = await sentForm(fetchMock);
    expect(form.get('text')).toBe('Erster Absatz.');
    expect(form.getAll('images')).toHaveLength(1);
  });

  it('gives each form its own line ids', () => {
    const { container } = render(ExamAnswerForm, { task: errorTask(), onsubmitted: vi.fn() });
    render(ExamAnswerForm, { task: errorTask({ id: 9 }), onsubmitted: vi.fn() });
    const ids = [...document.querySelectorAll('textarea')].map((t) => t.id);
    expect(new Set(ids).size).toBe(4);
    expect(container.querySelector('label')?.getAttribute('for')).toBe(container.querySelector('textarea')?.id);
  });
});
