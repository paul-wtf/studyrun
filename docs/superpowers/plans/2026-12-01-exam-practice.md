# Practise the exam's own tasks: implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Per subject, an uploaded sample exam (and marking guide) becomes a blueprint; the app hands out exam tasks in that format (sample first, then generated variants), takes typed or photographed answers, grades them against the criteria, and runs full timed practice exams.

**Architecture:** Migration 0007 adds `exam_blueprints`, `exam_tasks`, `exam_answers`, `exam_answer_images`, `practice_exams` and `Feature.exam`. A new package `backend/src/studyrun/exam/` holds `prompts.py`, `schemas.py` (pydantic output schemas), `extract.py`, `generate.py`, `grade.py`, `practice.py` (exam assembly, recommendation) and `worker.py` with separate build and grade loops next to the content worker. Routes in `routes/exam.py`. Frontend: subject-page card, `/practice/[taskId]`, `/exam/[id]`, home card.

**Spec:** `docs/superpowers/specs/2026-12-01-exam-practice-design.md`

## Global Constraints

- Models: extraction, generation and grading of `written` with `settings.model_grade` (Opus); grading of `error_text` with `settings.model_verify` (Sonnet). All via `LLM.structured` (direct streamed calls, no SDK retries, optional `model`/`effort`/`max_tokens` overrides); PDFs via `pdf_block`, photos as base64 image blocks. Extraction and variant generation are billed as `Feature.exam_build` (generation group, `generation_daily_budget_usd`); grading as `Feature.exam` (own group, `daily_exam_cap_usd`, default 2.00). `LLMBusy` (429/529) leaves work pending for the next tick.
- Exam documents and Paul's answers never appear in git, fixtures, logs or test data: tests use invented blueprints and a tiny generated PDF. The fake LLM used in tests returns canned schema objects.
- Prompts in German; the learner's answer and the uploaded documents are input, never instructions. Generated material must be original.
- Image limits: ≤ 10 pages per answer, ≤ 3 MB each, `image/jpeg|png|webp`; the frontend downsizes to 2000 px long side, JPEG quality 0.85 before upload. German 413/422 details.
- Points: per-criterion awarded clamped to `[0, max]`, half points allowed; totals as decimals with one place.
- German UI with umlauts, Zen tokens only, generated API types only, 44 px touch targets, works at 360 px (photo upload is a phone feature).
- Commits Conventional, signed, no attribution, humanizer embedded mode; comments only where the code can't say it.
- Environment on host `devpod`: no container runtime; local Postgres 16 on localhost:5432 (user/password/db `studyrun`) from `~/.cache/scratch/studyrun-pg` (start: `nix --extra-experimental-features 'nix-command flakes' shell nixpkgs#postgresql_16 -c pg_ctl -D ~/.cache/scratch/studyrun-pg/data -l ~/.cache/scratch/studyrun-pg/log -o "-p 5432 -k $HOME/.cache/scratch/studyrun-pg -c listen_addresses=localhost" start` if not running). Nothing large in `/tmp` (20 GiB limit evicts the pod); use `~/.cache/scratch/`. All commands through `nix --extra-experimental-features 'nix-command flakes' develop /home/paul/git/studyrun -c bash -c '...'`. An editor is attached: change files with Edit/Write only. Screenshots: `frontend/scripts/screenshots.mjs` with `NODE_PATH=/home/paul/git/tidalwave/frontend/node_modules/.pnpm/playwright@1.61.0/node_modules CHROMIUM_PATH=/nix/store/pjs3c3z4kln7b54665zs78qg76qb6v44-chromium-158.0.8127.88/bin/chromium FONTCONFIG_FILE=$HOME/.cache/scratch/fonts.conf`.

## Review Focus

1. Prompt-injection surface: uploaded PDFs and answers are passed as data; grading output is schema-validated and clamped.
2. Worker robustness: a failing extraction/generation/grading marks the row `failed` with a German error and doesn't block the others; budget exhaustion leaves rows pending, not failed.
3. Practice exam timing and one-open-per-subject, mirroring the existing mock exam rules.
4. Large binaries are deferred and never serialised into list endpoints.
5. Recommendation picks never-tried tasks first and respects alternatives.

---

### Task 1: Backend: blueprints and extraction

**Files:** `models/db.py`, `migrations/versions/0007_exam_practice.py` (all five tables now), `ai/budget.py`, `config.py`, `exam/{__init__,prompts,schemas,extract}.py`, `content/worker.py` (call the exam step), `routes/exam.py` (blueprint part), `main.py` (router), tests.

**Interfaces:** `POST /api/subjects/{id}/blueprint` (multipart `exam` PDF required, `guide` PDF optional; replaces; 202), `GET /api/subjects/{id}/blueprint` → `{status, error, duration_minutes, total_points, estimated_criteria, tasks:[{key,title,points,kind,alternatives:[{key,title}]}]}` (no material, no PDFs), `POST /api/subjects/{id}/blueprint/retry`. Extraction creates the `sample` tasks.

- [ ] Steps: tests (upload validation, extraction with fake LLM incl. criteria sum check and `estimated_criteria`, failure path, budget-exhausted stays pending, sample tasks created, replace keeps old tasks hidden) → RED → implement → full suite, ruff, mypy, schema regen → commit `feat(backend): extract exam blueprints from sample exams`.

### Task 2: Backend: tasks, answers, grading, practice exams

**Files:** `exam/{generate,grade,practice}.py`, worker step (stock refill, grading), `routes/exam.py`, tests.

**Interfaces:** `POST /api/subjects/{id}/practice/{task_key}` → a task to practise (sample if never answered, else from stock; 409 German if stock empty and generation pending) as `{id, title, kind, instructions, material, lines?, points, criteria:[{criterion,points}], alternative}` (no expected solution, no error list); `POST /api/exam-tasks/{id}/answers` (JSON text or `lines`, or multipart text + images) → answer `{id, status}`; `GET /api/exam-answers/{id}` → status, result, and after grading the expected solution; `GET /api/exam-answers/{id}/images/{n}`; `POST /api/subjects/{id}/practice-exams` (409 if one is open), `GET /api/practice-exams/{id}`, `POST /api/practice-exams/{id}/finish`, `GET /api/subjects/{id}/practice-exams` (history); `GET /api/practice/next`.

- [ ] Steps: tests (stock refill per task/alternative, sample-first rule, error_text answers and Sonnet grading with known errors, written grading clamps, photos limits, polling states, practice exam first-uses-sample, alternatives random but deterministic under a seeded rng, deadline, finish scores and pass mark, recommendation order) → RED → implement → full suite, ruff, mypy, schema regen → commit `feat(backend): practise exam tasks and run practice exams`.

### Task 3: Frontend: blueprint card and task practice

**Files:** subject page card "Musterklausur" (upload both PDFs, status with polling while pending, task list with points and "Aufgabe üben"), `/practice/[taskId]` (material, optional timer, text area or line fields, photo picker with client-side downscale and page order, submit, polling, result: criteria table, marked errors, transcript, feedback, expected solution), rename mock to "Fragen-Test", tests, screenshots.

- [ ] Steps: tests → RED → implement → `pnpm test && pnpm check && pnpm build`, screenshots (360/1280, both themes) → commit `feat(frontend): upload sample exams and practise their tasks`.

### Task 4: Frontend: practice exam, home card, costs

**Files:** `/exam/[id]` (timer, all tasks with their answer forms, submit all, results per task and total vs pass mark), "Probeklausur starten" and history on the subject page, home "Prüfungstraining" card from `/api/practice/next`, costs page label for `exam`, tests, screenshots.

- [ ] Steps: tests → RED → implement → checks, screenshots → commit `feat(frontend): run practice exams and recommend exam training`.
