<script lang="ts">
  import type { PracticeTask } from '#lib/api/models.ts';
  import { points } from '#lib/format.ts';

  let { task }: { task: PracticeTask } = $props();
  const uid = $props.id();

  const paragraphs = (text: string) => text.split(/\n\s*\n/).map((p) => p.trim()).filter(Boolean);
</script>

<section class="card stack" aria-label="Aufgabe">
  {#if task.intro}
    {#each paragraphs(task.intro) as p, i (i)}<p class="intro">{p}</p>{/each}
  {/if}
  {#each paragraphs(task.instructions) as p, i (i)}<p class="instructions">{p}</p>{/each}
  {#if task.criteria.length}
    <details>
      <summary>Bewertungskriterien</summary>
      <ul class="criteria">
        {#each task.criteria as c, i (i)}
          <li><span>{c.criterion}</span><span class="pts">{points(c.points)} P.</span></li>
        {/each}
      </ul>
    </details>
  {/if}
</section>

{#if task.material.trim()}
  <section class="card material" aria-labelledby="{uid}-material">
    <h2 id="{uid}-material">Material</h2>
    {#each paragraphs(task.material) as p, i (i)}<p>{p}</p>{/each}
  </section>
{/if}

<style>
  .stack p { margin-bottom: 0; }
  .intro { color: var(--text-muted); }
  .instructions { font-weight: 600; white-space: pre-line; overflow-wrap: anywhere; }
  .criteria { list-style: none; padding: 0; margin: 0; display: grid; gap: 0.3rem; }
  .criteria li { display: flex; justify-content: space-between; gap: 0.75rem; overflow-wrap: anywhere; }
  .pts { white-space: nowrap; color: var(--text-muted); font-variant-numeric: tabular-nums; }
  h2 { font-size: 1rem; color: var(--text-muted); margin: 0 0 0.75rem; }
  .material p {
    max-width: 68ch;
    margin: 0 0 1em;
    line-height: 1.7;
    white-space: pre-line;
    overflow-wrap: anywhere;
    hyphens: auto;
  }
  .material p:last-child { margin-bottom: 0; }
</style>
