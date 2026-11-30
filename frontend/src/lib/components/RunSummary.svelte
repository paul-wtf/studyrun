<script lang="ts">
  import type { RunSummaryData } from '#lib/api/models.ts';

  let { summary, back = '/', onmore }: { summary: RunSummaryData; back?: string; onmore: () => void } = $props();

  const open = $derived(summary.today_new < summary.target_new);
</script>

<div class="card stack">
  <h1>Geschafft</h1>
  <p><strong>{summary.correct} von {summary.answered} richtig</strong></p>
  {#if summary.chapters_introduced.length}
    <p class="muted">Neue Kapitel</p>
    <ul>
      {#each summary.chapters_introduced as title}
        <li>{title}</li>
      {/each}
    </ul>
  {/if}
  <p class="muted">
    Morgen {summary.due_tomorrow === 1 ? 'wartet 1 Wiederholung' : `warten ${summary.due_tomorrow} Wiederholungen`}.
  </p>
  <p class="muted">Heute: {summary.today_new} von {summary.target_new} neuen Fragen</p>
  {#if open}
    <button class="primary block" type="button" onclick={onmore}>Weiterlernen</button>
    <a class="btn block" href={back}>Fertig</a>
  {:else}
    <p><strong>Für heute geschafft</strong></p>
    <a class="btn primary block" href={back}>Fertig</a>
  {/if}
</div>
