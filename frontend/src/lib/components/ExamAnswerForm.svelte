<script lang="ts">
  import { untrack } from 'svelte';
  import { api, errorText, SessionExpiredError } from '#lib/api/client.ts';
  import type { ExamAnswerCreated, ExamAnswerIn, PracticeTask } from '#lib/api/models.ts';
  import PhotoPages, { type PhotoPage } from './PhotoPages.svelte';

  let {
    task,
    onsubmitted,
    photosOnly = false,
    examId = null
  }: {
    task: PracticeTask;
    onsubmitted: (created: ExamAnswerCreated) => void | Promise<void>;
    photosOnly?: boolean;
    examId?: number | null;
  } = $props();

  const uid = $props.id();
  const start = untrack(() => task);
  let text = $state('');
  let lines = $state((start.lines ?? []).map((l) => l.text));
  let pages = $state<PhotoPage[]>([]);
  let preparing = $state(false);
  let busy = $state(false);
  let error = $state('');

  const byLine = $derived(task.kind === 'error_text');
  const ready = $derived(!busy && !preparing && (byLine || (!photosOnly && text.trim() !== '') || pages.length > 0));

  function body(): ExamAnswerIn | FormData {
    if (byLine) return { lines: $state.snapshot(lines) };
    if (!pages.length) return { text };
    const form = new FormData();
    if (!photosOnly || text.trim() !== '') form.append('text', text);
    pages.forEach((p, i) => form.append('images', p.blob, `seite-${i + 1}.jpg`));
    return form;
  }

  async function submit() {
    if (!ready) return;
    busy = true;
    error = '';
    try {
      const path = examId === null ? `/api/exam-tasks/${task.id}/answers` : `/api/practice-exams/${examId}/tasks/${task.id}/answers`;
      await onsubmitted(await api.post<ExamAnswerCreated>(path, body()));
    } catch (e) {
      if (!(e instanceof SessionExpiredError)) error = errorText(e);
    } finally {
      busy = false;
    }
  }

  const errors = (n: number) => (n === 0 ? 'fehlerfrei' : `${n} Fehler`);
</script>

<form class="card stack" aria-label="Deine Antwort" onsubmit={(e) => { e.preventDefault(); void submit(); }}>
  <h2>Deine Antwort</h2>
  {#if byLine}
    <p class="muted">Berichtige jede Zeile direkt im Feld. Die Zahl sagt, wie viele Fehler in der Zeile stecken.</p>
    <ol class="lines">
      {#each task.lines ?? [] as line, i (i)}
        <li>
          <div class="head">
            <label for="{uid}-line-{i}">Zeile {i + 1}</label>
            <span class="chip" class:clean={line.errors === 0}>{errors(line.errors)}</span>
          </div>
          <textarea id="{uid}-line-{i}" rows="2" spellcheck="false" disabled={busy} bind:value={lines[i]}></textarea>
        </li>
      {/each}
    </ol>
  {:else}
    {#if !photosOnly}
      <label>
        Antwort
        <textarea bind:value={text} disabled={busy} rows="12" maxlength={task.limits.text_max_chars} placeholder="Tippe deine Antwort oder fotografiere deine handschriftlichen Seiten."></textarea>
      </label>
    {:else if text.trim()}
      <p class="muted">Dein getippter Entwurf wird mit den Fotos abgegeben.</p>
    {/if}
    <PhotoPages bind:pages bind:preparing disabled={busy} limits={task.limits} />
  {/if}
  <button type="submit" class="primary block" disabled={!ready}>{busy ? 'Wird abgegeben …' : photosOnly ? 'Fotos abgeben' : 'Abgeben'}</button>
  {#if error}<p class="error" role="alert">{error}</p>{/if}
</form>

<style>
  h2 { font-size: 1rem; color: var(--text-muted); margin: 0; }
  form p { margin-bottom: 0; }
  .lines { list-style: none; padding: 0; margin-bottom: 0; display: grid; gap: 0.75rem; }
  .head { display: flex; align-items: center; justify-content: space-between; gap: 0.5rem; margin-bottom: 0.3rem; }
  .head label { font-weight: 600; }
  .chip { background: var(--accent-soft); }
  .chip.clean { background: var(--surface0); }
  .lines textarea { min-height: 3.2rem; field-sizing: content; line-height: 1.45; }
</style>
