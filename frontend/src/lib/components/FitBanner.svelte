<script lang="ts">
  import { api, errorText, SessionExpiredError } from '#lib/api/client.ts';
  import type { Fit } from '#lib/api/models.ts';
  import { deDate } from '#lib/dates.ts';

  let { fit, count, pace, onchange }: { fit: Fit; count: number; pace: number; onchange: () => void } = $props();

  let busy = $state(false);
  let error = $state('');

  const decimal = (n: number) => n.toLocaleString('de-DE', { maximumFractionDigits: 1 });
  const needed = $derived(fit.needed_minutes_per_week);
  const hours = $derived(needed === null ? '' : decimal(needed / 60));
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

<section class="card stack fit" class:ok={fit.fits} class:bad={!fit.fits} aria-label="Passt der Plan?">
  <h2>{title}</h2>
  {#if fit.missing.length}
    <ul>
      {#each fit.missing as name (name)}
        <li>{name}</li>
      {/each}
    </ul>
  {/if}
  {#if fit.late_attempts.length}
    <p>Nach dem Lehrgangsende angemeldet: {fit.late_attempts.join(', ')} – Termin umbuchen.</p>
  {/if}
  {#if fit.missing.length}
    {#if needed !== null && fit.needed_pace_per_day !== null}
      <p>Mit etwa {hours} Stunden pro Woche (≈ {decimal(fit.needed_pace_per_day)} neue Fragen pro Tag) würde es passen.</p>
    {:else}
      <p>Auch mit 30 Stunden pro Woche passt es nicht. Prüfe das Lehrgangsende oder die erwarteten Hefte.</p>
    {/if}
  {/if}
  {#if !fit.fits && fit.uses_measured_pace}
    <p class="muted">
      Der Plan rechnet mit deinem gemessenen Tempo, nicht mit der Lernzeit.
      {#if needed !== null && fit.needed_pace_per_day !== null}
        Mehr Lernzeit ändert den Plan erst, wenn du sie auch lernst. Dein Tempo bisher: {decimal(pace)} pro Tag, nötig: {decimal(fit.needed_pace_per_day)}.
      {/if}
    </p>
  {/if}
  {#if needed !== null}
    <div class="actions">
      <button type="button" class="primary" disabled={busy} onclick={apply}>{hours} Stunden pro Woche einstellen</button>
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
