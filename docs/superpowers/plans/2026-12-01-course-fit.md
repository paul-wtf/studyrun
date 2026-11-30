# Plan the whole course: implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The planner reserves study time for subjects without (complete) material, knows the course end, assumes sittings beyond the published plan, and the plan page says whether all exams fit and what weekly study time would make them fit.

**Architecture:** Migration 0006 adds `subjects.expected_booklets` and `preferences.course_end`. `planning/effort.py` adds the missing-booklet estimate; `planning/__init__.py` builds the inputs (estimated effort, assumed sittings, course end); `planning/planner.py` drops the `no_material` path, honours the course end and reports `after_course_end`; a pure `planning/fit.py` bisects the needed study time. Frontend shows the fit summary, assumed sittings, estimated subjects, and edits course end and expected booklets.

**Spec:** `docs/superpowers/specs/2026-12-01-course-fit-design.md`

## Global Constraints

- `items_per_booklet` fallback 200; default expected booklets = round(mean booklets over subjects with booklets), min 1, fallback 3; pending pages keep `ITEMS_PER_PAGE = 2`.
- Course end default = last semester start + (last − second-to-last semester start) − 1 day; with fewer than two semesters: null (no course-end check).
- Assumed sittings: published sittings within the 12 months before the last published sitting, shifted by +52 weeks repeatedly while ≤ course end; never duplicate a published date's month for the same subject.
- Fit: 30-minute steps from the current setting up to 1800 minutes; days per week from preferences; `needed_minutes_per_week` null when 1800 doesn't fit; when it already fits, `needed_minutes_per_week` is null and `fits` true.
- German UI with umlauts, Zen tokens only, generated API types only; commits Conventional, signed, no attribution, humanizer embedded mode; no comments unless the code can't say it.
- Environment on host `devpod`: no container runtime; local Postgres 16 on localhost:5432 (user/password/db `studyrun`) from `~/.cache/scratch/studyrun-pg` (start: `nix --extra-experimental-features 'nix-command flakes' shell nixpkgs#postgresql_16 -c pg_ctl -D ~/.cache/scratch/studyrun-pg/data -l ~/.cache/scratch/studyrun-pg/log -o "-p 5432 -k $HOME/.cache/scratch/studyrun-pg -c listen_addresses=localhost" start` if not running). Nothing large in `/tmp` (20 GiB limit evicts the pod); use `~/.cache/scratch/`. All commands through `nix --extra-experimental-features 'nix-command flakes' develop /home/paul/git/studyrun -c bash -c '...'`. An editor is attached: change files with Edit/Write, not shell redirection.

## Review Focus

1. A subject with booklets but `expected_booklets` larger than uploaded (Mathe II: 1 of 3) gets the extra estimate; one with null stays complete.
2. The daily run never comes back empty because the first subject in the plan order is estimated without items.
3. No sitting after the course end is proposed; registered or planned attempts after it are kept but flagged.
4. Assumed sittings never appear for a subject whose published plan already covers the course end.
5. The bisection is monotonic and bounded (at most ~60 planner calls).

---

### Task 1: Backend

**Files:** `models/db.py`, `migrations/versions/0006_course_fit.py`, `planning/effort.py`, `planning/__init__.py`, `planning/planner.py`, `planning/fit.py` (new), `routes/plan.py`, `routes/preferences.py` (course_end in GET/PUT, validation: after today, German 422), `routes/subjects.py` (expected_booklets in SubjectOut and PATCH, 1–20), `study/assemble.py` (skip subjects without items in the order, if not already so), tests.

**Interfaces:** `PlanEntryOut` gains `estimated: bool`, `effort_items: int`, `assumed_sitting: bool`; `ConflictKind` gains `after_course_end`, `estimated` replaces `no_material`; `PlanOut.fit: {fits, course_end, missing, needed_minutes_per_week}`; preferences gain `course_end`; subjects gain `expected_booklets` and `effective_expected_booklets`.

- [ ] Step 1: tests (effort with missing booklets; default expected count; course-end default; assumed sittings incl. none when covered; planner never past course end and reports `after_course_end`; fit bisection incl. already fits / never fits; daily run skips an estimated first subject; route shapes; migration).
- [ ] Step 2: RED. Step 3: implement. Step 4: full backend suite, ruff, mypy src, regenerate `frontend/src/lib/api/schema.d.ts`.
- [ ] Step 5: commit `feat(backend): plan every subject up to the course end`.

### Task 2: Frontend

**Files:** plan page (fit banner at the top: "Alle 14 Prüfungen passen bis zum 30.09.2028." or "3 Prüfungen passen nicht bis zum Lehrgangsende: … Mit etwa 10 Stunden pro Woche würde es passen." with a button that sets that study time; "Lehrgangsende" field next to the study-time setting; entries mark "geschätzt (x Fragen)" and "voraussichtlicher Termin"), subject page ("Erwartete Hefte" field with the effective default as placeholder), tests, screenshots (`frontend/scripts/screenshots.mjs`, `NODE_PATH=/home/paul/git/tidalwave/frontend/node_modules/.pnpm/playwright@1.61.0/node_modules`, `CHROMIUM_PATH=/nix/store/pjs3c3z4kln7b54665zs78qg76qb6v44-chromium-158.0.8127.88/bin/chromium`, `FONTCONFIG_FILE=~/.cache/scratch/fonts.conf`, output `~/.cache/scratch/studyrun-shots/course-fit/`).

- [ ] Step 1: tests. Step 2: RED. Step 3: implement. Step 4: `pnpm test && pnpm check && pnpm build`, screenshots at 360 and 1280 in both themes, look at them.
- [ ] Step 5: commit `feat(frontend): show whether all exams fit before the course ends`.
