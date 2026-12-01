<script lang="ts">
  import { untrack } from 'svelte';
  import { page } from '$app/state';
  import { goto } from '$app/navigation';
  import { api, errorText, SessionExpiredError } from '#lib/api/client.ts';
  import type { ExamAnswer, ExamAnswerCreated, ExamAnswerSummary, PracticeTask } from '#lib/api/models.ts';
  import { points } from '#lib/format.ts';
  import ExamAnswerForm from '#lib/components/ExamAnswerForm.svelte';
  import ExamResult from '#lib/components/ExamResult.svelte';
  import ExamTaskView from '#lib/components/ExamTaskView.svelte';
  import MockTimer from '#lib/components/MockTimer.svelte';

  const POLL_MS = 3_000;

  let task = $state<PracticeTask | null>(null);
  let current = $state<ExamAnswer | null>(null);
  let answering = $state(false);
  let deadline = $state<string | null>(null);
  let timeUp = $state(false);
  let error = $state('');
  let actionError = $state('');
  let busy = $state(false);
  let stuck = $state(false);
  let announcement = $state('');
  let timer: ReturnType<typeof setTimeout> | undefined;
  let alive = true;
  let shown = 0;

  const graded = $derived(current?.status === 'graded' && current.result ? current : null);
  const meta = $derived(
    task
      ? [
          `${points(task.points)} Punkte`,
          `etwa ${task.suggested_minutes} Minuten`,
          task.source === 'sample' ? 'Aus der Musterklausur' : 'Neue Variante',
          task.alternative.title !== task.title ? task.alternative.title : null
        ].filter(Boolean).join(' · ')
      : ''
  );

  const waiting = (answer: ExamAnswer | null) => answer?.status === 'submitted' || answer?.status === 'grading';

  function show(answer: ExamAnswer) {
    if (answer.task_id !== shown) return;
    announcement = current?.id === answer.id && waiting(current) && answer.status === 'graded' ? 'Bewertung fertig.' : '';
    current = answer;
    clearTimeout(timer);
    if (alive && waiting(answer)) timer = setTimeout(() => void refresh(answer.id), POLL_MS);
  }

  async function refresh(answerId: number): Promise<boolean> {
    try {
      show(await api.get<ExamAnswer>(`/api/exam-answers/${answerId}`));
      error = '';
      return true;
    } catch (e) {
      if (e instanceof SessionExpiredError) return false;
      error = errorText(e);
      if (current?.id !== answerId) {
        stuck = true;
        return false;
      }
      show(current);
      return true;
    }
  }

  async function load(id: number) {
    stuck = false;
    error = '';
    try {
      const [t, answers] = await Promise.all([
        api.get<PracticeTask>(`/api/exam-tasks/${id}`),
        api.get<ExamAnswerSummary[]>(`/api/exam-tasks/${id}/answers`)
      ]);
      if (id !== shown) return;
      task = t;
      if (answers.length) await refresh(answers[0].id);
      else answering = true;
    } catch (e) {
      if (e instanceof SessionExpiredError) return;
      error = errorText(e);
      stuck = true;
    }
  }

  async function submitted(created: ExamAnswerCreated) {
    if (!(await refresh(created.id))) current = null;
    answering = false;
    deadline = null;
    timeUp = false;
  }

  async function act(fn: () => Promise<void>) {
    busy = true;
    actionError = '';
    try {
      await fn();
    } catch (e) {
      if (!(e instanceof SessionExpiredError)) actionError = errorText(e);
    } finally {
      busy = false;
    }
  }

  const regrade = () =>
    act(async () => {
      if (current) show(await api.post<ExamAnswer>(`/api/exam-answers/${current.id}/retry`));
    });

  const another = () =>
    act(async () => {
      if (!task) return;
      const next = await api.post<PracticeTask>(`/api/subjects/${task.subject_id}/practice/${encodeURIComponent(task.task_key)}`);
      await goto(`/practice/${next.id}`);
    });

  function startTimer(minutes: number) {
    timeUp = false;
    deadline = new Date(Date.now() + minutes * 60_000).toISOString();
  }

  $effect(() => {
    const id = Number(page.params.taskId);
    untrack(() => {
      shown = id;
      alive = true;
      task = null;
      current = null;
      answering = false;
      deadline = null;
      timeUp = false;
      actionError = '';
      announcement = '';
      void load(id);
    });
    return () => {
      alive = false;
      clearTimeout(timer);
    };
  });
</script>

{#snippet given(answer: ExamAnswer)}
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
{/snippet}

{#snippet actions(answer: ExamAnswer)}
  <div class="actions">
    {#if answering}
      <button type="button" disabled={busy} onclick={() => (answering = false)}>Zur letzten Antwort</button>
    {:else if answer.status === 'graded' || answer.status === 'failed'}
      <button type="button" disabled={busy} onclick={() => (answering = true)}>Nochmal beantworten</button>
    {/if}
    <button type="button" class:primary={!answering && answer.status === 'graded'} disabled={busy} onclick={another}>Neue Variante üben</button>
  </div>
  {#if actionError}<p class="error" role="alert">{actionError}</p>{/if}
{/snippet}

<div class="stack">
  {#if task}
    <p><a class="back" href="/subjects/{task.subject_id}">Zum Fach</a></p>
  {/if}
  {#if error}<p class="error" role="alert">{error}</p>{/if}
  {#if stuck}
    <button type="button" onclick={() => load(shown)}>Neu laden</button>
  {/if}
  {#if task}
    <header>
      <h1>{task.title}</h1>
      <p class="muted">{meta}</p>
    </header>

    <div aria-live="polite">
      {#if !answering && waiting(current)}
        <div class="note stack">
          <p class="status">{current?.status === 'grading' ? 'Wird bewertet …' : 'Eingereicht – die Bewertung startet gleich.'}</p>
          {#if current?.waiting_reason}<p class="muted">{current.waiting_reason}</p>{/if}
        </div>
      {:else if announcement}
        <span class="sr-only">{announcement}</span>
      {/if}
    </div>

    {#if !answering && current}
      {#if waiting(current)}
        <section class="card stack" aria-label="Deine Antwort">
          <h2>Deine Antwort</h2>
          {@render given(current)}
        </section>
      {:else if current.status === 'failed'}
        <section class="card stack" aria-label="Deine Antwort">
          <p class="error" role="alert">{current.error ?? 'Die Bewertung ist fehlgeschlagen.'}</p>
          <button type="button" class="primary" disabled={busy} onclick={regrade}>Nochmal bewerten</button>
          {@render given(current)}
        </section>
      {:else if graded?.result}
        <ExamResult answer={graded} result={graded.result} />
        <details class="card">
          <summary>Deine Antwort</summary>
          <div class="stack">{@render given(graded)}</div>
        </details>
      {/if}
      {@render actions(current)}
    {/if}

    <ExamTaskView {task} />

    {#if answering}
      <div class="timer-row note">
        {#if deadline}
          <MockTimer {deadline} onexpire={() => (timeUp = true)} />
          {#if timeUp}<p class="muted" role="status">Die vorgeschlagene Zeit ist um.</p>{/if}
          <button type="button" onclick={() => (deadline = null)}>Timer aus</button>
        {:else}
          <button type="button" onclick={() => task && startTimer(task.suggested_minutes)}>Timer starten ({task.suggested_minutes} Min.)</button>
        {/if}
      </div>
      {#key current?.id}
        <ExamAnswerForm {task} onsubmitted={submitted} />
      {/key}
      {#if current}{@render actions(current)}{/if}
    {/if}
  {/if}
</div>

<style>
  .back { display: inline-flex; align-items: center; min-height: 44px; text-decoration: none; font-weight: 600; }
  .stack > p { margin-bottom: 0; }
  header p { margin: 0; }
  h1 { overflow-wrap: anywhere; }
  section p { margin-bottom: 0; }
  .status { font-weight: 600; }
  .note p { margin-bottom: 0; }
  h2 { font-size: 1rem; color: var(--text-muted); margin: 0; }
  .timer-row { display: flex; flex-wrap: wrap; align-items: center; gap: 0.5rem 1rem; }
  .timer-row p { margin: 0; }
  .timer-row button { min-height: 44px; padding: 0.4rem 1rem; }
  .prose { white-space: pre-wrap; overflow-wrap: anywhere; line-height: 1.6; }
  .given-lines { margin-bottom: 0; padding-left: 1.6rem; display: grid; gap: 0.25rem; overflow-wrap: anywhere; }
  .pages { list-style: none; padding: 0; margin-bottom: 0; display: grid; grid-template-columns: repeat(auto-fill, minmax(110px, 1fr)); gap: 0.5rem; }
  .pages img { display: block; width: 100%; aspect-ratio: 3 / 4; object-fit: cover; border-radius: var(--r-xs); background: var(--surface0); }
  details.card summary { padding: 0; min-height: 44px; display: flex; align-items: center; }
  .actions { display: grid; grid-template-columns: repeat(auto-fit, minmax(10rem, 1fr)); gap: 0.6rem; }
</style>
