<script lang="ts" module>
  export interface PhotoPage {
    id: number;
    blob: Blob;
    url: string;
  }
</script>

<script lang="ts">
  import { onDestroy } from 'svelte';
  import type { AnswerLimits } from '#lib/api/models.ts';
  import { megabytes } from '#lib/format.ts';
  import { PhotoError, preparePhoto } from '#lib/images.ts';

  let {
    pages = $bindable([]),
    preparing = $bindable(false),
    disabled = false,
    limits
  }: { pages?: PhotoPage[]; preparing?: boolean; disabled?: boolean; limits: AnswerLimits } = $props();

  let error = $state('');
  let next = 0;
  let alive = true;
  const maxPages = $derived(limits.max_pages);

  async function add(input: HTMLInputElement) {
    const files = [...(input.files ?? [])];
    input.value = '';
    if (!files.length) return;
    error = '';
    preparing = true;
    try {
      for (const file of files) {
        if (pages.length >= maxPages) {
          error = `Höchstens ${maxPages} Seiten pro Antwort.`;
          break;
        }
        try {
          const { page, thumb } = await preparePhoto(file, limits.image_max_bytes);
          if (!alive) return;
          if (pages.reduce((sum, p) => sum + p.blob.size, page.size) > limits.total_max_bytes) {
            error = `Mit ${file.name} wären die Seiten zusammen zu groß (höchstens ${megabytes(limits.total_max_bytes)}).`;
            continue;
          }
          pages = [...pages, { id: ++next, blob: page, url: URL.createObjectURL(thumb) }];
        } catch (e) {
          if (!alive) return;
          error = e instanceof PhotoError ? e.message : `${file.name} ließ sich nicht als Bild lesen.`;
        }
      }
    } finally {
      if (alive) preparing = false;
    }
  }

  function remove(i: number) {
    URL.revokeObjectURL(pages[i].url);
    pages = pages.filter((_, j) => j !== i);
  }

  function move(i: number, by: number) {
    const list = [...pages];
    [list[i], list[i + by]] = [list[i + by], list[i]];
    pages = list;
  }

  onDestroy(() => {
    alive = false;
    pages.forEach((p) => URL.revokeObjectURL(p.url));
  });
</script>

<div class="stack">
  <label>
    Fotos hinzufügen
    <input type="file" accept="image/*" multiple disabled={disabled || preparing || pages.length >= maxPages} onchange={(e) => add(e.currentTarget)} />
  </label>
  <p class="muted">Bis zu {maxPages} Seiten, in der Reihenfolge, in der sie gelesen werden sollen.</p>
  {#if preparing}<p class="muted" role="status">Fotos werden vorbereitet …</p>{/if}
  {#if error}<p class="error" role="alert">{error}</p>{/if}
  {#if pages.length}
    <ul class="pages" aria-label="Seiten">
      {#each pages as p, i (p.id)}
        <li>
          <img src={p.url} alt="Seite {i + 1}" />
          <span class="n">Seite {i + 1}</span>
          <div class="tools">
            <button type="button" aria-label="Seite {i + 1} nach vorn" disabled={disabled || i === 0} onclick={() => move(i, -1)}>←</button>
            <button type="button" aria-label="Seite {i + 1} nach hinten" disabled={disabled || i === pages.length - 1} onclick={() => move(i, 1)}>→</button>
            <button type="button" aria-label="Seite {i + 1} entfernen" {disabled} onclick={() => remove(i)}>✕</button>
          </div>
        </li>
      {/each}
    </ul>
  {/if}
</div>

<style>
  .stack p { margin-bottom: 0; }
  input[type='file'] { display: block; margin-top: 0.5rem; }
  .pages { list-style: none; padding: 0; margin-bottom: 0; display: grid; grid-template-columns: repeat(auto-fill, minmax(15rem, 1fr)); gap: 0.5rem; }
  .pages li {
    display: grid;
    grid-template-columns: 64px 1fr;
    grid-template-rows: auto 1fr;
    gap: 0.35rem 0.75rem;
    background: var(--mantle);
    border-radius: var(--r-sm);
    padding: 0.5rem;
  }
  img { grid-row: span 2; width: 64px; aspect-ratio: 3 / 4; object-fit: cover; border-radius: var(--r-xs); background: var(--surface0); }
  .n { font-size: 0.85rem; font-weight: 600; color: var(--text-muted); }
  .tools { display: flex; gap: 0.25rem; align-self: end; }
  .tools button { min-height: 44px; min-width: 44px; padding: 0; }
</style>
