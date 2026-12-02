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
      if (file.name.startsWith('mb')) return { page: new Blob([new Uint8Array(1024 * 1024)]), thumb: new Blob(['t']) };
      return { page: new Blob([`klein:${file.name}`], { type: 'image/jpeg' }), thumb: new Blob(['t'], { type: 'image/jpeg' }) };
    })
  };
});

import { preparePhoto } from '#lib/images.ts';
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
    vi.mocked(preparePhoto).mockClear();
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

  it('takes the page limit from the task', async () => {
    const limits = { ...writtenTask().limits, max_pages: 3 };
    render(ExamAnswerForm, { task: writtenTask({ limits }), onsubmitted: vi.fn() });
    expect(screen.getByText(/Bis zu 3 Seiten/)).toBeInTheDocument();
    await userEvent.upload(screen.getByLabelText('Fotos hinzufügen'), Array.from({ length: 4 }, (_, i) => photo(`p${i}.jpg`)));
    expect(await screen.findByText('Höchstens 3 Seiten pro Antwort.')).toBeInTheDocument();
    expect(within(screen.getByRole('list', { name: 'Seiten' })).getAllByRole('listitem')).toHaveLength(3);
    expect(screen.getByLabelText('Fotos hinzufügen')).toBeDisabled();
  });

  it('shrinks photos against the size limit of the task', async () => {
    const limits = { ...writtenTask().limits, image_max_bytes: 1_000_000 };
    render(ExamAnswerForm, { task: writtenTask({ limits }), onsubmitted: vi.fn() });
    await userEvent.upload(screen.getByLabelText('Fotos hinzufügen'), [photo('a.jpg')]);
    await vi.waitFor(() => expect(preparePhoto).toHaveBeenCalledWith(expect.any(File), 1_000_000));
  });

  it('refuses a page that would make the answer too large in total', async () => {
    const limits = { ...writtenTask().limits, total_max_bytes: 2 * 1024 * 1024 };
    render(ExamAnswerForm, { task: writtenTask({ limits }), onsubmitted: vi.fn() });
    await userEvent.upload(screen.getByLabelText('Fotos hinzufügen'), [photo('mb1.jpg'), photo('mb2.jpg'), photo('mb3.jpg')]);
    expect(await screen.findByText('Mit mb3.jpg wären die Seiten zusammen zu groß (höchstens 2 MB).')).toBeInTheDocument();
    await vi.waitFor(() => expect(screen.getByRole('button', { name: 'Abgeben' })).toBeEnabled());
    expect(within(screen.getByRole('list', { name: 'Seiten' })).getAllByRole('listitem')).toHaveLength(2);
  });

  it('caps the typed answer at the text limit of the task', () => {
    const limits = { ...writtenTask().limits, text_max_chars: 12 };
    render(ExamAnswerForm, { task: writtenTask({ limits }), onsubmitted: vi.fn() });
    expect(screen.getByRole('textbox', { name: 'Antwort' })).toHaveAttribute('maxlength', '12');
  });

  it('stops preparing photos once the form is gone', async () => {
    let release = () => {};
    vi.mocked(preparePhoto).mockImplementationOnce(
      () =>
        new Promise((done) => {
          release = () => done({ page: new Blob(['p']), thumb: new Blob(['t']) });
        })
    );
    const { unmount } = render(ExamAnswerForm, { task: writtenTask(), onsubmitted: vi.fn() });
    await userEvent.upload(screen.getByLabelText('Fotos hinzufügen'), [photo('a.jpg'), photo('b.jpg')]);
    await vi.waitFor(() => expect(preparePhoto).toHaveBeenCalledTimes(1));
    unmount();
    release();
    await new Promise((done) => setTimeout(done, 20));
    expect(URL.createObjectURL).not.toHaveBeenCalled();
    expect(preparePhoto).toHaveBeenCalledTimes(1);
  });

  it('sends an answer given in a practice exam to that exam', async () => {
    const onsubmitted = vi.fn();
    const { calls } = mockApi({ 'POST /api/practice-exams/30/tasks/7/answers': () => json(202, { id: 55, status: 'submitted' }) });
    render(ExamAnswerForm, { task: writtenTask(), examId: 30, onsubmitted });
    await userEvent.type(screen.getByRole('textbox', { name: 'Antwort' }), 'Text');
    await userEvent.click(screen.getByRole('button', { name: 'Abgeben' }));
    await vi.waitFor(() => expect(onsubmitted).toHaveBeenCalledWith({ id: 55, status: 'submitted' }));
    expect(calls.map((c) => c.path)).toEqual(['/api/practice-exams/30/tasks/7/answers']);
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
