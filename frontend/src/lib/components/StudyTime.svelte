<script lang="ts">
  import { api, errorText, SessionExpiredError } from '#lib/api/client.ts';
  import type { Preferences, PreferencesIn } from '#lib/api/models.ts';
  import { addDays, addYears, deDate, today } from '#lib/dates.ts';

  let { preferences, onchange }: { preferences: Preferences; onchange: () => void } = $props();

  let hours = $state<string | null>(null);
  let days = $state<string | null>(null);
  let courseEnd = $state<string | null>(null);
  let busy = $state(false);
  let error = $state('');

  const shownHours = $derived(hours ?? String(Math.round((preferences.study_minutes_per_week / 60) * 100) / 100));
  const shownDays = $derived(days ?? String(preferences.study_days_per_week));
  const shownEnd = $derived(courseEnd ?? preferences.course_end ?? '');
  const decimal = (n: number) => n.toLocaleString('de-DE', { maximumFractionDigits: 1 });

  async function save(event: SubmitEvent) {
    event.preventDefault();
    const body: PreferencesIn = {
      study_minutes_per_week: Math.round(Number(shownHours) * 60),
      study_days_per_week: Number(shownDays)
    };
    if (courseEnd !== null) body.course_end = courseEnd || null;
    busy = true;
    error = '';
    try {
      await api.put('/api/preferences', body);
      hours = null;
      days = null;
      courseEnd = null;
      onchange();
    } catch (e) {
      if (!(e instanceof SessionExpiredError)) error = errorText(e);
    } finally {
      busy = false;
    }
  }
</script>

<section class="card stack" aria-labelledby="study-time-title">
  <h2 id="study-time-title">Lernzeit</h2>
  <form class="stack" onsubmit={save}>
    <div class="fields">
      <label>
        Lernzeit pro Woche (Stunden)
        <input type="number" inputmode="decimal" min="1" max="50" step="any" value={shownHours} oninput={(e) => (hours = e.currentTarget.value)} />
      </label>
      <label>
        Lerntage pro Woche
        <input type="number" inputmode="numeric" min="1" max="7" step="1" value={shownDays} oninput={(e) => (days = e.currentTarget.value)} />
      </label>
      <label>
        Lehrgangsende
        <input type="date" min={addDays(today(), 1)} max={addYears(today(), 10)} value={shownEnd} oninput={(e) => (courseEnd = e.currentTarget.value)} />
      </label>
    </div>
    <p class="muted">
      {#if !preferences.effective_course_end}
        Kein Lehrgangsende bekannt: Trag zwei Semesterstarts ein oder gib es hier an, sonst wird nicht geprüft, ob alle Prüfungen passen.
      {:else if preferences.course_end}
        Leer lassen für die Voreinstellung aus den Semesterstarts.
      {:else}
        Voreinstellung aus den Semesterstarts: {deDate(preferences.effective_course_end)}.
      {/if}
    </p>
    <p class="muted">Ziel: ≈ {preferences.new_per_study_day} neue Fragen pro Lerntag, Tempo {decimal(preferences.pace_per_day)} pro Tag</p>
    {#if error}<p class="error" role="alert">{error}</p>{/if}
    <button class="primary" type="submit" disabled={busy || (hours === null && days === null && courseEnd === null)}>Speichern</button>
  </form>
</section>

<style>
  h2 { font-size: 1rem; color: var(--text-muted); margin: 0; }
  .fields { display: grid; grid-template-columns: repeat(auto-fit, minmax(10rem, 1fr)); gap: 0.75rem; }
  .muted { margin-bottom: 0; }
</style>
