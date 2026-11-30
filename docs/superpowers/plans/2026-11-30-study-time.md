# Study time drives the pace: implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A weekly study-time setting sets the daily target of new items, which caps daily intake and drives the planner's fallback pace; the UI shows the target and offers "Weiterlernen".

**Architecture:** A single-row `preferences` table and API; a pure `study/target.py` that computes the daily target; run assembly stops new items once today's new count reaches the target; `planning/pace.py` uses the target as fallback; frontend edits the setting on the plan page and shows progress on home and in the run summary.

**Tech Stack:** as before.

**Spec:** `docs/superpowers/specs/2026-11-30-study-time-design.md`

## Global Constraints

- Defaults: `study_minutes_per_week = 360`, `study_days_per_week = weekly_goal_days` (4); `review_factor = 4`; minutes per kind mc 0.7, true_false 0.5, cloze 0.8, free 2.5; mix weights mc 0.5, true_false 0.15, cloze 0.15, free 0.2 (the generation prompt's mix). Constants live in `config.py`.
- `new_per_study_day = floor(budget_per_day / ((1 + review_factor) × avg_item_minutes))`, `budget_per_day = minutes_per_week / days_per_week`, minimum 1. 6 h / 4 days → 17 (floor of 17.2).
- "Today's new items" = items whose first ReviewLog falls on today's Berlin day (any run kind).
- Run size per run unchanged (`run_review_cap` 8, `run_new_items` 4); a run takes `min(run_new_items, target − today_new)` new items, never negative; intros only when new items are still allowed.
- Planner fallback pace = `new_per_study_day × days_per_week / 7`; measured pace unchanged.
- Validation: minutes 60–3000, days 1–7, German 422 details.
- Environment on host `devpod`: no container runtime; Postgres 16 runs locally on localhost:5432 (user/password/db `studyrun`) from `~/.cache/scratch/studyrun-pg` (start with `nix --extra-experimental-features 'nix-command flakes' shell nixpkgs#postgresql_16 -c pg_ctl -D ~/.cache/scratch/studyrun-pg/data -l ~/.cache/scratch/studyrun-pg/log -o "-p 5432 -k $HOME/.cache/scratch/studyrun-pg -c listen_addresses=localhost" start` if it isn't running). Write anything large to `~/.cache/scratch/`, never `/tmp` (20 GiB limit evicts the pod). All build/test commands through the repo dev shell: `nix --extra-experimental-features 'nix-command flakes' develop /home/paul/git/studyrun -c bash -c '...'`.
- Commits: Conventional, signed, no attribution, humanizer embedded mode; comments only where the code can't speak; German UI with umlauts; Zen tokens only; generated API types only.

## Review Focus

1. 23:30 vs 00:10 Berlin: today's new count resets at Berlin midnight.
2. A subject run and a daily run on the same day share the target.
3. The target is reached mid-run: the next run brings reviews only, never an empty run when reviews or pull-forward exist.
4. Changing the setting immediately changes the plan's pace and today's target.
5. Very small settings (60 minutes, 7 days) still give a target ≥ 1.

---

### Task 1: Backend

**Files:** `backend/src/studyrun/models/db.py` (Preferences), `backend/migrations/versions/0005_preferences.py`, `backend/src/studyrun/study/target.py`, `backend/src/studyrun/routes/preferences.py`, `backend/src/studyrun/study/assemble.py`, `backend/src/studyrun/planning/pace.py`, `backend/src/studyrun/routes/runs.py` (RunSummaryOut / RunOut gain `today_new`, `target_new`), `backend/src/studyrun/routes/progress.py` (`today: {new, target}`), `backend/src/studyrun/config.py`, tests.

**Interfaces:**
- `Preferences(id=1, study_minutes_per_week: int, study_days_per_week: int, updated_at)`; `async get_preferences(session, settings) -> Preferences` (creates the default row if missing).
- `target.new_per_study_day(prefs, settings) -> int`; `target.pace_per_day(prefs, settings) -> float`; `async today_new_count(session, settings, now) -> int`.
- `GET /api/preferences` → `{study_minutes_per_week, study_days_per_week, new_per_study_day, pace_per_day}`; `PUT /api/preferences {study_minutes_per_week?, study_days_per_week?}` same shape.
- `GET /api/progress` gains `today: {new: int, target: int}`; run responses gain `today_new`, `target_new`.

- [ ] Step 1: tests — target math (6h/4d → 17; 60 min/7d → 1; bounds 422), migration test passes with 0005, intake cap (target 5, 3 learned today → next daily run has ≤ 2 new; at target → no new, no intro, reviews still present), Berlin midnight reset, subject and daily runs share the count, planner fallback uses the target pace, PUT changes `/api/plan` pace.
- [ ] Step 2: RED. Step 3: implement. Step 4: full backend suite, ruff, mypy, regenerate `schema.d.ts`.
- [ ] Step 5: commit `feat(backend): derive the daily target from the weekly study time`.

### Task 2: Frontend

**Files:** plan page (setting field "Lernzeit pro Woche" in hours with 0.5 steps and "Lerntage pro Woche", shows "≈ N neue Fragen pro Lerntag, Tempo X pro Tag"), home (`Heute: x von N neuen Fragen`, progress bar), `RunSummary` ("Weiterlernen" starts the next run of the same kind when `today_new < target_new`, else "Für heute geschafft"), tests, screenshots via `frontend/scripts/screenshots.mjs` (NODE_PATH to a node_modules with playwright; write to `~/.cache/scratch/studyrun-shots/study-time/`).

- [ ] Step 1: tests (PUT sends minutes; home shows the count; summary offers Weiterlernen only below the target and starts a new run). Step 2: RED. Step 3: implement. Step 4: `pnpm test && pnpm check && pnpm build`, screenshots at 360 and 1280 both themes, look at them.
- [ ] Step 5: commit `feat(frontend): set the weekly study time and keep learning after a run`.
