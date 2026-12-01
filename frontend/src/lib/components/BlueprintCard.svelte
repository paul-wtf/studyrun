<script lang="ts">
  import { onMount } from 'svelte';
  import { goto } from '$app/navigation';
  import { api, ApiError, errorText, SessionExpiredError } from '#lib/api/client.ts';
  import type { Blueprint, BlueprintTask, PracticeExam, PracticeExamSummary, PracticeTask, StoppedVariant } from '#lib/api/models.ts';
  import { points, tryLater } from '#lib/format.ts';
  import { pollDelay } from '#lib/poll.ts';

  let { subjectId, openExamId = null }: { subjectId: number; openExamId?: number | null } = $props();

  let blueprint = $state<Blueprint | null>(null);
  let loaded = $state(false);
  let error = $state('');
  let exam = $state<File | null>(null);
  let guide = $state<File | null>(null);
  let uploading = $state(false);
  let uploadError = $state('');
  let uploads = $state(0);
  let announcement = $state('');
  let replacing = $state(false);
  let busy = $state(false);
  let picking = $state<string | null>(null);
  let taskErrors = $state<Record<string, string>>({});
  let starting = $state(false);
  let examError = $state('');
  let restarting = $state(false);
  let variantsError = $state('');
  let timer: ReturnType<typeof setTimeout> | undefined;
  let alive = true;
  let latest = 0;

  const facts = $derived(
    [
      blueprint?.duration_minutes != null ? `${blueprint.duration_minutes} Minuten` : null,
      blueprint?.total_points != null ? `${points(blueprint.total_points)} Punkte` : null
    ].filter(Boolean).join(' · ')
  );

  function begin() {
    clearTimeout(timer);
    return ++latest;
  }

  function schedule() {
    clearTimeout(timer);
    if (alive && blueprint?.status === 'pending') timer = setTimeout(load, pollDelay(blueprint.waiting_reason));
  }

  function show(next: Blueprint | null) {
    announcement = blueprint?.status === 'pending' && next?.status === 'ready' ? 'Auswertung fertig.' : '';
    blueprint = next;
    schedule();
  }

  async function load() {
    const mine = begin();
    try {
      const next = await api.get<Blueprint>(`/api/subjects/${subjectId}/blueprint`);
      if (mine !== latest) return;
      show(next);
      error = '';
    } catch (e) {
      if (e instanceof SessionExpiredError || mine !== latest) return;
      if (e instanceof ApiError && e.status === 404) show(null);
      else {
        error = errorText(e);
        schedule();
      }
    }
    loaded = true;
  }

  async function upload() {
    if (!exam || uploading) return;
    uploading = true;
    uploadError = '';
    const form = new FormData();
    form.append('exam', exam);
    if (guide) form.append('guide', guide);
    begin();
    try {
      show(await api.post<Blueprint>(`/api/subjects/${subjectId}/blueprint`, form));
      exam = null;
      guide = null;
      taskErrors = {};
      replacing = false;
      uploads++;
    } catch (e) {
      if (e instanceof SessionExpiredError) return;
      uploadError = errorText(e);
      schedule();
    } finally {
      uploading = false;
    }
  }

  async function retry() {
    busy = true;
    error = '';
    begin();
    try {
      show(await api.post<Blueprint>(`/api/subjects/${subjectId}/blueprint/retry`));
    } catch (e) {
      if (e instanceof SessionExpiredError) return;
      error = errorText(e);
      schedule();
    } finally {
      busy = false;
    }
  }

  async function retryVariants() {
    restarting = true;
    variantsError = '';
    begin();
    try {
      show(await api.post<Blueprint>(`/api/subjects/${subjectId}/blueprint/variants/retry`));
      announcement = 'Neue Aufgaben werden erzeugt.';
    } catch (e) {
      if (e instanceof SessionExpiredError) return;
      variantsError = errorText(e);
      schedule();
    } finally {
      restarting = false;
    }
  }

  function variantName(stopped: StoppedVariant) {
    const task = blueprint?.tasks.find((t) => t.key === stopped.task_key);
    if (!task) return stopped.task_key;
    const alternative = task.alternatives.find((a) => a.key === stopped.alternative);
    return task.alternatives.length > 1 && alternative ? `${task.title} · ${alternative.title}` : task.title;
  }

  async function practise(task: BlueprintTask) {
    picking = task.key;
    taskErrors = { ...taskErrors, [task.key]: '' };
    try {
      const handed = await api.post<PracticeTask>(`/api/subjects/${subjectId}/practice/${encodeURIComponent(task.key)}`);
      await goto(`/practice/${handed.id}`);
    } catch (e) {
      if (e instanceof SessionExpiredError) return;
      taskErrors = { ...taskErrors, [task.key]: e instanceof ApiError && e.status === 409 ? tryLater(errorText(e)) : errorText(e) };
    } finally {
      picking = null;
    }
  }

  async function startExam() {
    starting = true;
    examError = '';
    try {
      const exam = await api.post<PracticeExam>(`/api/subjects/${subjectId}/practice-exams`);
      await goto(`/exam/${exam.id}`);
    } catch (e) {
      if (e instanceof SessionExpiredError) return;
      if (e instanceof ApiError && e.status === 409) {
        const running = await api
          .get<PracticeExamSummary[]>(`/api/subjects/${subjectId}/practice-exams`)
          .then((all) => all.find((x) => x.finished_at === null))
          .catch(() => undefined);
        if (running) return void (await goto(`/exam/${running.id}`));
        examError = tryLater(errorText(e));
      } else examError = errorText(e);
    } finally {
      starting = false;
    }
  }

  onMount(() => {
    void load();
    return () => {
      alive = false;
      clearTimeout(timer);
    };
  });
</script>

{#snippet uploadForm()}
  {#key uploads}
  <form class="stack" onsubmit={(e) => { e.preventDefault(); void upload(); }}>
    <label>
      Klausur (PDF)
      <input type="file" accept="application/pdf" disabled={uploading} onchange={(e) => { exam = e.currentTarget.files?.[0] ?? null; uploadError = ''; }} />
    </label>
    <label>
      Bewertungshinweise (PDF, optional)
      <input type="file" accept="application/pdf" disabled={uploading} onchange={(e) => { guide = e.currentTarget.files?.[0] ?? null; uploadError = ''; }} />
    </label>
    <button type="submit" class="primary" disabled={uploading || !exam}>{uploading ? 'Wird hochgeladen …' : 'Hochladen'}</button>
    {#if uploadError}<p class="error" role="alert">{uploadError}</p>{/if}
  </form>
  {/key}
{/snippet}

<section class="card stack" aria-labelledby="blueprint-title">
  <h2 id="blueprint-title">Musterklausur</h2>
  {#if error}<p class="error" role="alert">{error}</p>{/if}
  <div class="stack" aria-live="polite">
    {#if blueprint?.status === 'pending'}
      <p class="status">Wird ausgewertet – das kann einige Minuten dauern.</p>
      {#if blueprint.waiting_reason}<p class="muted">{blueprint.waiting_reason}</p>{/if}
    {:else if announcement}
      <span class="sr-only">{announcement}</span>
    {/if}
  </div>
  {#if !loaded}
    <p class="muted">Wird geladen …</p>
  {:else if blueprint === null}
    <p class="muted">
      Lade eine alte Klausur hoch, am besten mit Bewertungshinweisen oder Erwartungshorizont. Ihre Aufgaben werden zu
      Übungsaufgaben, danach kommen neue Varianten derselben Art.
    </p>
    {@render uploadForm()}
  {:else}
    {#if blueprint.status === 'failed'}
      <p class="error" role="alert">{blueprint.error ?? 'Die Auswertung ist fehlgeschlagen.'}</p>
      <button type="button" disabled={busy} onclick={retry}>Nochmal auswerten</button>
    {:else if blueprint.status === 'ready'}
      {#if facts}<p class="muted">{facts}</p>{/if}
      {#if blueprint.estimated_criteria}
        <p class="muted">Ohne Bewertungshinweise sind die Bewertungskriterien geschätzt.</p>
      {/if}
      <ul class="tasks" aria-label="Aufgaben">
        {#each blueprint.tasks as task (task.key)}
          <li>
            <div class="task">
              <div class="what">
                <strong>{task.title}</strong>
                <span class="muted">{points(task.points)} Punkte</span>
                {#if task.alternatives.length > 1}
                  <span class="muted alternatives">
                    Eine von {task.alternatives.length} Varianten: {task.alternatives.map((a) => a.title).join(', ')}
                  </span>
                {/if}
              </div>
              <button
                type="button"
                aria-label="Aufgabe üben: {task.title}"
                disabled={picking !== null}
                onclick={() => practise(task)}
              >{picking === task.key ? 'Wird geöffnet …' : 'Aufgabe üben'}</button>
            </div>
            {#if taskErrors[task.key]}<p class="error" role="alert">{taskErrors[task.key]}</p>{/if}
          </li>
        {/each}
      </ul>
      {#if blueprint.stopped_variants.length}
        <div class="stopped stack" role="group" aria-labelledby="stopped-title">
          <p id="stopped-title" class="status">Neue Varianten angehalten</p>
          <p class="muted">Für diese Aufgaben ließen sich dreimal hintereinander keine neuen Varianten schreiben:</p>
          <ul>
            {#each blueprint.stopped_variants as stopped (`${stopped.task_key}/${stopped.alternative}`)}
              <li>
                <strong>{variantName(stopped)}</strong>
                {#if stopped.error}<span class="error">{stopped.error}</span>{/if}
              </li>
            {/each}
          </ul>
          <button type="button" class="block" disabled={restarting} onclick={retryVariants}>
            {restarting ? 'Wird gestartet …' : 'Neue Aufgaben erneut erzeugen'}
          </button>
          {#if variantsError}<p class="error" role="alert">{variantsError}</p>{/if}
        </div>
      {/if}
      <div class="exam stack">
        {#if openExamId !== null}
          <a class="btn block" href="/exam/{openExamId}">Weiter zur Probeklausur</a>
        {:else}
          <button type="button" class="block" disabled={starting} onclick={startExam}>{starting ? 'Wird gestartet …' : 'Probeklausur starten'}</button>
          <p class="muted">
            {blueprint.tasks.length}
            {blueprint.tasks.length === 1 ? 'Aufgabe' : 'Aufgaben'}{blueprint.duration_minutes != null ? ` in ${blueprint.duration_minutes} Minuten` : ''}, bewertet erst nach der Abgabe.
          </p>
        {/if}
        {#if examError}<p class="error" role="alert">{examError}</p>{/if}
      </div>
    {/if}
    <details bind:open={replacing}>
      <summary>Andere Musterklausur hochladen</summary>
      <p class="muted">Ersetzt die bisherige. Was du schon geübt hast, bleibt erhalten.</p>
      {@render uploadForm()}
    </details>
  {/if}
</section>

<style>
  h2 { font-size: 1rem; color: var(--text-muted); margin: 0; }
  section p { margin-bottom: 0; }
  .status { font-weight: 600; }
  input[type='file'] { display: block; margin-top: 0.5rem; }
  .tasks { list-style: none; padding: 0; margin-bottom: 0; display: grid; gap: 0.75rem; }
  .tasks li + li { border-top: 1px solid var(--surface0); padding-top: 0.75rem; }
  .task { display: flex; flex-wrap: wrap; align-items: center; gap: 0.5rem 1rem; }
  .what { display: flex; flex-direction: column; gap: 0.1rem; flex: 1 1 12rem; min-width: 0; overflow-wrap: anywhere; }
  .task button { min-height: 44px; padding: 0.4rem 1rem; }
  .tasks .error { margin-top: 0.4rem; }
  .exam, .stopped { border-top: 1px solid var(--surface0); padding-top: 0.75rem; }
  .stopped ul { margin: 0; padding-left: 1.2rem; display: grid; gap: 0.4rem; }
  .stopped li { overflow-wrap: anywhere; }
  .stopped li span { display: block; }
  details > p { margin: 0 0 0.75rem; }
</style>
