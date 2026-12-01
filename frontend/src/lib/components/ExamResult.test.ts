import { describe, expect, it } from 'vitest';
import { render, screen, within } from '@testing-library/svelte';
import { answer, result } from '#lib/test/examFixtures.ts';
import ExamResult from './ExamResult.svelte';

const graded = (extra = {}, res = {}) => {
  const a = answer({ status: 'graded', result: result(res), expected: 'Am Samstag, dem 5. Juli, feierte der Verein …', ...extra });
  return { answer: a, result: a.result! };
};

describe('ExamResult', () => {
  it('shows the total, the criteria, the marked errors, the feedback and the expected solution', () => {
    render(ExamResult, graded());
    expect(screen.getByText('22,5 / 30 Punkte')).toBeInTheDocument();
    expect(screen.getByRole('region', { name: 'Bewertung' })).toBeInTheDocument();
    expect(screen.queryByRole('progressbar')).not.toBeInTheDocument();
    const rows = within(screen.getByRole('table', { name: 'Kriterien' })).getAllByRole('row').slice(1);
    expect(rows).toHaveLength(2);
    expect(rows[0]).toHaveTextContent('Sachlichkeit');
    expect(rows[0]).toHaveTextContent('Eine Wertung im zweiten Absatz.');
    expect(rows[0]).toHaveTextContent('7,5 / 10');
    const marked = screen.getByRole('list', { name: 'Markierte Fehler' });
    expect(marked).toHaveTextContent('leider total chaotisch');
    expect(marked).toHaveTextContent('ungeplant');
    expect(marked).toHaveTextContent('Ausdruck');
    expect(screen.getByText('Solider Bericht, achte auf neutrale Wörter.')).toBeInTheDocument();
    expect(screen.getByText('Erwartete Lösung')).toBeInTheDocument();
    expect(screen.getByText(/Am Samstag, dem 5\. Juli/)).not.toBeVisible();
    expect(screen.queryByText('Abschrift deiner Fotos')).not.toBeInTheDocument();
  });

  it('shows the transcript of photographed pages', () => {
    render(ExamResult, graded({ pages: 2 }, { transcript: 'Am Samtag fand das Fest statt.' }));
    expect(screen.getByText('Abschrift deiner Fotos')).toBeInTheDocument();
    expect(screen.getByText('Am Samtag fand das Fest statt.')).toBeInTheDocument();
  });

  it('lists the errors of an error text as found or missed', () => {
    render(
      ExamResult,
      graded({}, {
        marked_errors: [],
        known_errors: [
          { line: 1, wrong: 'vieleicht', right: 'vielleicht', kind: 'spelling', corrected: true },
          { line: 3, wrong: 'das', right: 'dass', kind: 'grammar', corrected: false }
        ]
      })
    );
    const items = within(screen.getByRole('list', { name: 'Fehler im Text' })).getAllByRole('listitem');
    expect(items[0]).toHaveTextContent('Zeile 1');
    expect(items[0]).toHaveTextContent('vieleicht');
    expect(items[0]).toHaveTextContent('vielleicht');
    expect(items[0]).toHaveTextContent('gefunden');
    expect(items[1]).toHaveTextContent('übersehen');
    expect(screen.queryByRole('list', { name: 'Markierte Fehler' })).not.toBeInTheDocument();
  });
});
