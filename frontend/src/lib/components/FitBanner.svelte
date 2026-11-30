<script lang="ts">
  import { api, errorText, SessionExpiredError } from '#lib/api/client.ts';
  import type { Fit } from '#lib/api/models.ts';
  import { deDate } from '#lib/dates.ts';

  let { fit, count, pace, unchecked, onchange }: { fit: Fit; count: number; pace: number; unchecked: string[]; onchange: () => void } = $props();

  let busy = $state(false);
  let error = $state('');

  const decimal = (n: number) => n.toLocaleString('de-DE', { maximumFractionDigits: 1 });
  const needed = $derived(fit.needed_minutes_per_week);
  const hours = $derived(needed === null ? '' : needed === 60 ? '1 Stunde' : `${decimal(needed / 60)} Stunden`);
  const more = $derived(needed !== null && needed > fit.study_minutes_per_week);
  const checked = $derived(fit.course_end !== null);
  const until = $derived(fit.course_end ? `bis zum Lehrgangsende (${deDate(fit.course_end)})` : 'in den Plan');
  const title = $derived.by(() => {
    if (fit.fits) {
      if (!fit.course_end) return 'Ohne Lehrgangsende prüft der Plan nicht, ob alle Prüfungen passen.';
      return `${count === 1 ? 'Die Prüfung passt' : `Alle ${count} Prüfungen passen`} bis zum ${deDate(fit.course_end)}.`;
    }
    if (fit.missing.length) return `${fit.missing.length === 1 ? '1 Prüfung passt' : `${fit.missing.length} Prüfungen passen`} nicht ${until}.`;
    return `Nicht alles passt zum Lehrgangsende (${fit.course_end ? deDate(fit.course_end) : ''}).`;
  });

  async function apply() {
    busy = true;
    error = '';
    try {
      await api.put('/api/preferences', { study_minutes_per_week: needed });
      onchange();
    } catch (e) {
      if (!(e instanceof SessionExpiredError)) error = errorText(e);
    } finally {
      busy = false;
    }
  }
</script>

<section class="card stack fit" class:ok={fit.fits && checked} class:bad={!fit.fits} role="status" aria-label="Passt der Plan?">
  <h2>{title}</h2>
  {#if fit.missing.length}
    <ul>
      {#each fit.missing as name (name)}
        <li>{name}</li>
      {/each}
    </ul>
  {/if}
  {#if fit.late_attempts.length}
    <p>Nach dem Lehrgangsende geplant oder angemeldet: {fit.late_attempts.join(', ')} – Termin ändern.</p>
  {/if}
  {#if fit.missing.length}
    {#if needed === null || fit.needed_pace_per_day === null}
      <p>Auch mit 50 Stunden pro Woche passt es nicht. Prüfe das Lehrgangsende oder die erwarteten Hefte.</p>
    {:else if !more && !fit.uses_measured_pace}
      <p>Rechnerisch würde es schon mit etwa {hours} pro Woche passen; dein Plan scheitert an der Terminfolge, nicht an der Zeit.</p>
    {:else}
      <p>Mit etwa {hours} pro Woche (≈ {decimal(fit.needed_pace_per_day)} neue Fragen pro Tag) würde es passen.</p>
    {/if}
  {/if}
  {#if !fit.fits && fit.uses_measured_pace}
    <p class="muted">
      Der Plan rechnet mit deinem gemessenen Tempo, nicht mit der Lernzeit.
      {#if needed !== null && fit.needed_pace_per_day !== null}
        {more ? 'Mehr Lernzeit ändert den Plan erst, wenn du sie auch lernst.' : 'Deine Lernzeit reicht dafür, wenn du sie auch lernst.'}
        Dein Tempo bisher: {decimal(pace)} pro Tag, nötig: {decimal(fit.needed_pace_per_day)}.
      {/if}
    </p>
  {/if}
  {#if unchecked.length}
    <p class="muted">Nicht geprüft, weil Semesterstart, Termine oder Ergebnis fehlen: {unchecked.join(', ')}.</p>
  {/if}
  {#if more}
    <div class="actions">
      <button type="button" class="primary" disabled={busy} onclick={apply}>{hours} pro Woche einstellen</button>
    </div>
  {/if}
  {#if error}<p class="error" role="alert">{error}</p>{/if}
</section>

<style>
  .fit.ok { box-shadow: var(--glass-shadow), inset 4px 0 0 var(--success); }
  .fit.bad { box-shadow: var(--glass-shadow), inset 4px 0 0 var(--error); }
  .fit { display: grid; gap: 0.75rem; }
  .fit > :global(*) { margin: 0; }
  h2 { font-size: 1rem; }
  ul { padding-left: 1.2rem; display: grid; gap: 0.15rem; }
  .actions button { min-height: 44px; }
  @media (max-width: 600px) {
    .actions button { width: 100%; }
  }
</style>
