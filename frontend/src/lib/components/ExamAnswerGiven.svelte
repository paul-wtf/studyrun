<script lang="ts">
  import type { ExamAnswer } from '#lib/api/models.ts';

  let { answer }: { answer: ExamAnswer } = $props();
</script>

{#if answer.text}<p class="prose">{answer.text}</p>{/if}
{#if answer.lines}
  <ol class="given-lines">
    {#each answer.lines as line, i (i)}<li>{line}</li>{/each}
  </ol>
{/if}
{#if answer.pages > 0}
  <ul class="pages" aria-label="Deine Seiten">
    {#each Array.from({ length: answer.pages }, (_, i) => i + 1) as n (n)}
      <li>
        <a href="/api/exam-answers/{answer.id}/images/{n}" target="_blank" rel="noopener">
          <img src="/api/exam-answers/{answer.id}/images/{n}" alt="Seite {n}" loading="lazy" />
        </a>
      </li>
    {/each}
  </ul>
{/if}

<style>
  .prose { margin-bottom: 0; white-space: pre-wrap; overflow-wrap: anywhere; line-height: 1.6; }
  .given-lines { margin-bottom: 0; padding-left: 1.6rem; display: grid; gap: 0.25rem; overflow-wrap: anywhere; }
  .pages { list-style: none; padding: 0; margin-bottom: 0; display: grid; grid-template-columns: repeat(auto-fill, minmax(110px, 1fr)); gap: 0.5rem; }
  .pages img { display: block; width: 100%; aspect-ratio: 3 / 4; object-fit: cover; border-radius: var(--r-xs); background: var(--surface0); }
</style>
