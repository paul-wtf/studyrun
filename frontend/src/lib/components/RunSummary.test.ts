import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/svelte';
import userEvent from '@testing-library/user-event';
import RunSummary from './RunSummary.svelte';

const SUMMARY = {
  answered: 5,
  correct: 3,
  chapters_introduced: ['Die Zelle'],
  due_tomorrow: 4,
  today_new: 4,
  target_new: 17
};

describe('RunSummary', () => {
  it('shows the totals and a link home', () => {
    render(RunSummary, { props: { summary: SUMMARY, onmore: vi.fn() } });
    expect(screen.getByText('3 von 5 richtig')).toBeInTheDocument();
    expect(screen.getByText('Die Zelle')).toBeInTheDocument();
    expect(screen.getByText(/4 Wiederholungen/)).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Fertig' })).toHaveAttribute('href', '/');
  });

  it('shows today against the target', () => {
    render(RunSummary, { props: { summary: SUMMARY, onmore: vi.fn() } });
    expect(screen.getByText('Heute: 4 von 17 neuen Fragen')).toBeInTheDocument();
  });

  it('offers Weiterlernen below the target and starts the next run', async () => {
    const onmore = vi.fn();
    render(RunSummary, { props: { summary: SUMMARY, onmore } });
    await userEvent.click(screen.getByRole('button', { name: 'Weiterlernen' }));
    expect(onmore).toHaveBeenCalledOnce();
    expect(screen.queryByText('Für heute geschafft')).not.toBeInTheDocument();
  });

  it('says the day is done once the target is reached', () => {
    render(RunSummary, { props: { summary: { ...SUMMARY, today_new: 17 }, onmore: vi.fn() } });
    expect(screen.getByText('Für heute geschafft')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Weiterlernen' })).not.toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Fertig' })).toBeInTheDocument();
  });

  it('treats a target exceeded by earlier runs as done', () => {
    render(RunSummary, { props: { summary: { ...SUMMARY, today_new: 20 }, onmore: vi.fn() } });
    expect(screen.getByText('Für heute geschafft')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Weiterlernen' })).not.toBeInTheDocument();
  });
});
