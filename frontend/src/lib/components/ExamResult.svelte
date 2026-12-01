<script lang="ts">
  import type { ExamAnswer, MarkedErrorKind } from '#lib/api/models.ts';
  import { points } from '#lib/format.ts';

  let { answer, result }: { answer: ExamAnswer; result: NonNullable<ExamAnswer['result']> } = $props();

  const KIND: Record<MarkedErrorKind, string> = {
    spelling: 'Rechtschreibung',
    punctuation: 'Zeichensetzung',
    grammar: 'Grammatik',
    expression: 'Ausdruck',
    content: 'Inhalt'
  };

  const share = $derived(result.max_points > 0 ? result.points / result.max_points : 0);
</script>

<section class="card stack" aria-labelledby="result-title">
  <h2 id="result-title">Bewertung</h2>
  <p class="total">{points(result.points)} / {points(result.max_points)} Punkte</p>
  <div class="bar" role="progressbar" aria-label="Anteil der Punkte" aria-valuemin="0" aria-valuemax="100" aria-valuenow={Math.round(share * 100)}>
    <span style:width="{Math.round(share * 100)}%"></span>
  </div>
  {#if result.feedback}<p class="feedback">{result.feedback}</p>{/if}

  <table aria-label="Bewertung">
    <thead>
      <tr><th scope="col">Kriterium</th><th scope="col" class="pts">Punkte</th></tr>
    </thead>
    <tbody>
      {#each result.criteria as c, i (i)}
        <tr>
          <td>
            <span class="criterion">{c.criterion}</span>
            {#if c.comment}<span class="muted comment">{c.comment}</span>{/if}
          </td>
          <td class="pts">{points(c.awarded)} / {points(c.max)}</td>
        </tr>
      {/each}
    </tbody>
  </table>

  {#if result.known_errors?.length}
    <h3>Fehler im Text</h3>
    <ul class="errors" aria-label="Fehler im Text">
      {#each result.known_errors as e, i (i)}
        <li>
          <span class="muted">Zeile {e.line}</span>
          <span><s>{e.wrong}</s> → <strong>{e.right}</strong></span>
          <span class="chip" class:found={e.corrected} class:missed={!e.corrected}>{e.corrected ? 'gefunden' : 'übersehen'}</span>
        </li>
      {/each}
    </ul>
  {/if}

  {#if result.marked_errors.length}
    <h3>Markierte Fehler</h3>
    <ul class="errors" aria-label="Markierte Fehler">
      {#each result.marked_errors as e, i (i)}
        <li>
          <span><s>{e.quote}</s> → <strong>{e.correction}</strong></span>
          <span class="chip">{KIND[e.kind]}</span>
        </li>
      {/each}
    </ul>
  {/if}

  {#if answer.pages > 0 && result.transcript}
    <details>
      <summary>Abschrift deiner Fotos</summary>
      <p class="prose">{result.transcript}</p>
    </details>
  {/if}

  {#if answer.expected}
    <details>
      <summary>Erwartete Lösung</summary>
      <p class="prose">{answer.expected}</p>
    </details>
  {/if}
</section>

<style>
  h2 { font-size: 1rem; color: var(--text-muted); margin: 0; }
  h3 { font-size: 0.95rem; margin-bottom: 0; }
  h3 + .errors { margin-top: 0.4rem; }
  section p { margin-bottom: 0; }
  .total { font-family: var(--font-display); font-size: 1.6rem; font-weight: 700; font-variant-numeric: tabular-nums; }
  .bar { height: 8px; border-radius: 4px; background: var(--surface0); overflow: hidden; }
  .bar span { display: block; height: 100%; background: var(--accent); }
  table { width: 100%; border-collapse: collapse; }
  th { text-align: left; font-size: 0.85rem; color: var(--text-muted); font-weight: 600; padding: 0 0 0.35rem; }
  td { vertical-align: top; padding: 0.55rem 0; border-top: 1px solid var(--surface0); }
  .pts { text-align: right; white-space: nowrap; padding-left: 0.75rem; font-variant-numeric: tabular-nums; font-weight: 600; }
  .criterion { display: block; font-weight: 600; overflow-wrap: anywhere; }
  .comment { display: block; margin-top: 0.15rem; }
  .errors { list-style: none; padding: 0; margin-bottom: 0; display: grid; gap: 0.5rem; }
  .errors li { display: flex; flex-wrap: wrap; align-items: baseline; gap: 0.25rem 0.6rem; overflow-wrap: anywhere; }
  s { color: var(--error); text-decoration-thickness: 2px; }
  .found { background: var(--success-soft); }
  .missed { background: var(--error-soft); }
  .prose { white-space: pre-wrap; overflow-wrap: anywhere; line-height: 1.6; }
</style>
