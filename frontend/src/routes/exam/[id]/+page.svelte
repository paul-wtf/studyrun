<script lang="ts">
  import { onMount, tick } from 'svelte';
  import { page } from '$app/state';
  import { api, errorText, SessionExpiredError } from '#lib/api/client.ts';
  import type { ExamAnswer, PracticeExam } from '#lib/api/models.ts';
  import { deDateTime, deTime } from '#lib/dates.ts';
  import { points } from '#lib/format.ts';
  import ExamAnswerForm from '#lib/components/ExamAnswerForm.svelte';
  import ExamAnswerGiven from '#lib/components/ExamAnswerGiven.svelte';
  import ExamResult from '#lib/components/ExamResult.svelte';
  import ExamTaskView from '#lib/components/ExamTaskView.svelte';
  import MockTimer from '#lib/components/MockTimer.svelte';
  import { pollDelay } from '#lib/poll.ts';

  const id = Number(page.params.id);

  let exam = $state<PracticeExam | null>(null);
  let offset = $state(0);
  let error = $state('');
  let timeUp = $state(false);
  let confirming = $state(false);
  let finishing = $state(false);
  let finishError = $state('');
  let retrying = $state<number | null>(null);
  let retryError = $state<{ answerId: number; text: string } | null>(null);
  let handInButton = $state<HTMLButtonElement | null>(null);
  let announcement = $state('');
  let confirmBox = $state<HTMLElement | null>(null);
  let timer: ReturnType<typeof setTimeout> | undefined;
  let alive = true;
  let latest = 0;

  const finished = $derived(exam?.finished_at != null);
  const total = $derived(exam?.entries.length ?? 0);
  const open = $derived(exam?.entries.filter((e) => e.answer === null).length ?? 0);
  const maxPoints = $derived(exam?.entries.reduce((sum, e) => sum + e.task.points, 0) ?? 0);
  const waitingReason = $derived(exam?.entries.find((e) => e.answer?.waiting_reason)?.answer?.waiting_reason ?? null);
  const share = $derived(exam?.points != null && exam.max_points ? exam.points / exam.max_points : 0);

  $effect(() => {
    confirmBox?.focus();
  });

  const serverNow = () => Date.now() + offset;

  function begin() {
    clearTimeout(timer);
    return ++latest;
  }

  function schedule() {
    clearTimeout(timer);
    if (alive && exam?.finished_at && exam.grading) timer = setTimeout(() => void refresh(), pollDelay(waitingReason));
  }

  function show(next: PracticeExam) {
    announcement = exam?.finished_at && exam.grading && !next.grading ? 'Bewertung fertig.' : '';
    offset = Date.parse(next.now) - Date.now();
    exam = next;
    schedule();
  }

  async function refresh() {
    const mine = begin();
    try {
      const fresh = await api.get<PracticeExam>(`/api/practice-exams/${id}`);
      if (mine !== latest) return;
      if (fresh.expired) timeUp = true;
      show(fresh);
      error = '';
    } catch (e) {
      if (e instanceof SessionExpiredError || mine !== latest) return;
      error = errorText(e);
      schedule();
    }
  }

  async function finish() {
    if (finishing || !exam || exam.finished_at) return;
    finishing = true;
    confirming = false;
    finishError = '';
    begin();
    try {
      show(await api.post<PracticeExam>(`/api/practice-exams/${id}/finish`));
    } catch (e) {
      if (!(e instanceof SessionExpiredError)) finishError = errorText(e);
    } finally {
      finishing = false;
    }
  }

  async function regrade(answer: ExamAnswer) {
    retrying = answer.id;
    retryError = null;
    begin();
    try {
      await api.post<ExamAnswer>(`/api/exam-answers/${answer.id}/retry`);
      await refresh();
    } catch (e) {
      if (e instanceof SessionExpiredError) return;
      retryError = { answerId: answer.id, text: errorText(e) };
      schedule();
    } finally {
      retrying = null;
    }
  }

  async function keepWorking() {
    confirming = false;
    await tick();
    handInButton?.focus();
  }

  const blank = (a: ExamAnswer) => !a.text && !a.lines?.length && a.pages === 0;

  onMount(() => {
    void (async () => {
      try {
        const fresh = await api.get<PracticeExam>(`/api/practice-exams/${id}`);
        show(fresh);
        timeUp = fresh.expired || serverNow() >= Date.parse(fresh.deadline);
        if (!fresh.finished_at && serverNow() >= Date.parse(fresh.answers_until)) await finish();
      } catch (e) {
        if (!(e instanceof SessionExpiredError)) error = errorText(e);
      }
    })();
    return () => {
      alive = false;
      clearTimeout(timer);
    };
  });
</script>

<div class="stack">
  {#if exam}
    <p><a class="back" href="/subjects/{exam.subject_id}">Zum Fach</a></p>
    <header>
      <h1>Probeklausur</h1>
      <p class="muted">
        {finished
          ? `vom ${deDateTime(exam.started_at)} · bestanden ab ${exam.pass_mark} %`
          : `${total} ${total === 1 ? 'Aufgabe' : 'Aufgaben'} · ${points(maxPoints)} Punkte · bestanden ab ${exam.pass_mark} %`}
      </p>
    </header>
  {/if}

  <div aria-live="polite">
    {#if exam && finished && exam.grading}
      <div class="note stack">
        <p class="status">Wird bewertet – das kann einige Minuten dauern.</p>
        {#if waitingReason}<p class="muted">{waitingReason}</p>{/if}
      </div>
    {:else if exam && !finished && timeUp}
      <p class="note">
        Die Zeit ist um. Bis {deTime(exam.answers_until)} Uhr kannst du noch Fotos deiner handschriftlichen Seiten hochladen, danach
        wird die Probeklausur abgegeben. Was du schon getippt und nicht abgegeben hast, geht mit den Fotos mit.
      </p>
    {:else if announcement}
      <span class="sr-only">{announcement}</span>
    {/if}
  </div>

  {#if error}<p class="error" role="alert">{error}</p>{/if}

  {#if exam && !finished}
    <div class="top">
      <span class="where" role="status">{total - open} von {total} abgegeben</span>
      {#if timeUp}
        <MockTimer deadline={exam.answers_until} {offset} onexpire={finish} />
      {:else}
        <MockTimer deadline={exam.deadline} {offset} onexpire={() => (timeUp = true)} />
      {/if}
    </div>
    {#if !timeUp}
      <p class="muted">
        Gib jede Aufgabe ab, sobald sie fertig ist. Getippte Antworten nimmt die Probeklausur bis zum Ende der Zeit an, Fotos
        handschriftlicher Seiten bis {deTime(exam.answers_until)} Uhr.
      </p>
    {/if}

    {#each exam.entries as entry, i (entry.task.id)}
      <section class="task stack" aria-labelledby="task-{entry.task.id}">
        <div>
          <h2 id="task-{entry.task.id}">Aufgabe {i + 1}: {entry.task.title}</h2>
          <p class="muted">{points(entry.task.points)} Punkte · etwa {entry.task.suggested_minutes} Minuten</p>
        </div>
        <ExamTaskView task={entry.task} />
        {#if entry.answer}
          <div class="card stack">
            <p class="handed"><span class="chip done">Abgegeben</span> <span class="muted">um {deTime(entry.answer.created_at)} Uhr</span></p>
            <ExamAnswerGiven answer={entry.answer} />
          </div>
        {:else if !timeUp || entry.task.kind === 'written'}
          <ExamAnswerForm task={entry.task} examId={id} photosOnly={timeUp} onsubmitted={refresh} />
        {:else}
          <p class="card muted">Nicht abgegeben</p>
        {/if}
      </section>
    {/each}

    {#if confirming}
      <div class="card stack" role="group" aria-labelledby="confirm-title" tabindex="-1" bind:this={confirmBox}>
        <h2 id="confirm-title">Abgeben?</h2>
        <p>
          {open === 0
            ? 'Alle Aufgaben sind abgegeben.'
            : open === 1
              ? `1 von ${total} Aufgaben ist noch nicht abgegeben und zählt mit 0 Punkten.`
              : `${open} von ${total} Aufgaben sind noch nicht abgegeben und zählen mit 0 Punkten.`}
          Danach kannst du nichts mehr ändern.
        </p>
        <div class="pair">
          <button type="button" onclick={keepWorking}>Weiter bearbeiten</button>
          <button type="button" class="primary" disabled={finishing} onclick={finish}>Jetzt abgeben</button>
        </div>
      </div>
    {:else}
      <button type="button" class="primary block" disabled={finishing} bind:this={handInButton} onclick={() => (confirming = true)}>Probeklausur abgeben</button>
    {/if}
    {#if finishError}<p class="error" role="alert">{finishError}</p>{/if}
  {:else if exam}
    <section class="card stack" aria-labelledby="total-title">
      <h2 id="total-title">Ergebnis</h2>
      {#if exam.grading || exam.points === null || exam.max_points === null}
        <p class="muted">Die Punkte stehen fest, sobald alle Aufgaben bewertet sind.</p>
      {:else}
        <p class="total">{points(exam.points)} / {points(exam.max_points)} Punkte</p>
        <div class="bar" aria-hidden="true"><span style:width="{Math.round(share * 100)}%"></span></div>
        <p class="verdict">
          {#if exam.passed !== null}
            <span class="chip" class:passed={exam.passed} class:failed={!exam.passed}>{exam.passed ? 'Bestanden' : 'Nicht bestanden'}</span>
          {/if}
          <span class="muted">{Math.round(share * 100)} % · bestanden ab {exam.pass_mark} %</span>
        </p>
        {#if exam.passed === null}
          <p class="muted">Eine Aufgabe ist noch nicht bewertet. Bewerte sie unten noch einmal, dann steht fest, ob du bestanden hast.</p>
        {/if}
      {/if}
    </section>

    {#each exam.entries as entry, i (entry.task.id)}
      <section class="task stack" aria-labelledby="task-{entry.task.id}">
        <div>
          <h2 id="task-{entry.task.id}">Aufgabe {i + 1}: {entry.task.title}</h2>
          <p class="muted">{points(entry.task.points)} Punkte</p>
        </div>
        {#if entry.answer?.status === 'graded' && entry.answer.result}
          <ExamResult answer={entry.answer} result={entry.answer.result} />
        {:else if entry.answer?.status === 'failed'}
          <div class="card stack">
            <p class="error" role="alert">{entry.answer.error ?? 'Die Bewertung ist fehlgeschlagen.'}</p>
            <button type="button" class="primary" disabled={retrying !== null} onclick={() => entry.answer && regrade(entry.answer)}>Nochmal bewerten</button>
            {#if retryError?.answerId === entry.answer.id}<p class="error" role="alert">{retryError.text}</p>{/if}
          </div>
        {:else}
          <p class="note status">Wird bewertet …</p>
        {/if}
        <details class="card">
          <summary>Deine Antwort</summary>
          <div class="stack">
            {#if !entry.answer || blank(entry.answer)}
              <p class="muted">Nicht abgegeben</p>
            {:else}
              <ExamAnswerGiven answer={entry.answer} />
            {/if}
          </div>
        </details>
        <details class="card">
          <summary>Aufgabe</summary>
          <div class="stack"><ExamTaskView task={entry.task} /></div>
        </details>
      </section>
    {/each}
  {:else if !error}
    <p class="muted note">Lade …</p>
  {/if}
</div>

<style>
  .back { display: inline-flex; align-items: center; min-height: 44px; text-decoration: none; font-weight: 600; }
  .stack > p { margin-bottom: 0; }
  header p { margin: 0; }
  h1 { overflow-wrap: anywhere; }
  .note p { margin-bottom: 0; }
  .status { font-weight: 600; }
  .top {
    position: sticky;
    top: var(--viewport-top);
    z-index: 10;
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 0.75rem;
    padding: 0.35rem 0.5rem 0.35rem 1rem;
    border-radius: var(--r-lg);
    background: var(--base);
    box-shadow: var(--glass-shadow);
  }
  .where { font-weight: 600; font-variant-numeric: tabular-nums; }
  .task { scroll-margin-top: calc(var(--viewport-top) + 4rem); }
  .task + .task { border-top: 1px solid var(--surface0); padding-top: 1.25rem; }
  .task h2 { font-size: 1.15rem; margin: 0; overflow-wrap: anywhere; }
  .task h2 + p { margin: 0.15rem 0 0; }
  .card p { margin-bottom: 0; }
  .handed { display: flex; flex-wrap: wrap; align-items: center; gap: 0.25rem 0.6rem; }
  .done { background: var(--success-soft); }
  .pair { display: grid; grid-template-columns: 1fr 1fr; gap: 0.6rem; }
  [role='group'] h2 { font-size: 1rem; color: var(--text-muted); margin: 0; }
  [role='group']:focus { outline: none; }
  section > h2#total-title { font-size: 1rem; color: var(--text-muted); margin: 0; }
  .total { font-family: var(--font-display); font-size: 2rem; font-weight: 700; letter-spacing: -0.02em; line-height: 1.1; font-variant-numeric: tabular-nums; }
  .bar { height: 8px; border-radius: 2px; background: var(--surface0); overflow: hidden; }
  .bar span { display: block; height: 100%; background: var(--accent); }
  .verdict { display: flex; flex-wrap: wrap; align-items: center; gap: 0.25rem 0.75rem; }
  .passed { background: var(--success-soft); }
  .failed { background: var(--error-soft); }
  details.card summary { padding: 0; min-height: 44px; display: flex; align-items: center; }
</style>
