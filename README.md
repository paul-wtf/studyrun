# studyrun

A single-user study app. You upload a course booklet as a PDF, studyrun splits it into
chapters, has Claude generate and verify practice items per chapter, and schedules them as
daily runs with spaced repetition (FSRS). Free-text answers are graded by Claude. The UI and
all generated content are German. A weekly study time (default 6 hours over 4 days) sets the
daily target of new items and the planner's pace until there is enough history.

- `backend/`: FastAPI, SQLAlchemy, Alembic, PostgreSQL. A worker inside the API process
  drives generation and verification through the Message Batches API. Exam practice runs in
  two loops of its own (building and grading) with direct streamed calls.
- `frontend/`: SvelteKit (static adapter), served by nginx.
- `helm/studyrun/`: Helm chart for both images plus a migration hook.

There is no authentication in the app. Put it behind a forward-auth proxy.

Booklets and generated content never go into git. Tests build their own invented PDFs.

Modules can belong to a subject (Fach) with exam sittings. The subjects page imports subjects
from a JSON file with semester start dates (labels like `3a`, `3b`) and, per subject, the exam
duration, the earliest and recommended semester and the sittings. The
[design's import section](docs/superpowers/specs/2026-11-24-subjects-and-exam-plan-design.md#import)
has the format. The plan proposes a sitting per subject from the material still to learn and
the recent pace, with at most one exam a month and registration closing 21 days before.
Subjects without all their booklets count with an estimate (expected booklets times the mean
item count of a finished booklet), so the plan reserves time for them. Sittings are proposed
only up to the course end, which defaults to one semester after the last semester start and can
be changed on the plan page. Where the published exam plan stops, last year's sittings repeat
52 weeks later as assumed dates. The plan page says whether every exam fits before the course
end and, if not, how many hours a week would make it fit. The
daily run brings in new items in the plan's order, and a subject's mock exam opens once 80 %
of its chapters are introduced. The JSON of a real exam plan stays out of git like the
booklets.

Per subject you can upload a sample exam and its marking guide. Claude reads the exam's
structure from them: duration, tasks, points, alternatives and marking criteria. "Aufgabe
üben" hands out the sample's own task first and then original variants Claude writes from
the subject's booklets, kept one per task in stock for subjects in use. Answers are typed,
corrected line by line (error texts) or photographed by hand, and Claude grades them against
the criteria with points, marked errors, a transcript of the photos and the expected
solution. A practice exam runs the whole exam against the clock and the pass mark, and the
home page recommends the task to practise next. Sample exams, marking guides and answers stay
in the database and never go into git.

## Local development

Tools (Python 3.12, uv, Node 24, pnpm, helm) come from the nix dev shell:

    nix --extra-experimental-features 'nix-command flakes' develop

Start Postgres (any Postgres 16 with user, password and database `studyrun` works):

    docker compose -f backend/docker-compose.yml up -d postgres

Backend:

    cd backend
    uv sync
    uv run alembic upgrade head
    STUDYRUN_ANTHROPIC_API_KEY=... uv run uvicorn studyrun.main:app --port 8080 --reload
    uv run pytest -v

Tests use the database `studyrun_test`; point `STUDYRUN_TEST_DATABASE_URL` elsewhere if
needed. Lint and types: `uv run ruff check src tests` and `uv run mypy src`.

Frontend:

    cd frontend
    pnpm install
    pnpm dev
    pnpm check && pnpm test

`pnpm dev` serves the app on http://localhost:5173 and proxies `/api` to the backend on
port 8080, so start the backend first.

`frontend/scripts/screenshots.mjs` screenshots every page of a build against fixture data;
its header says how to run it.

After an API change, regenerate the client types:

    cd backend && uv run python -c "from studyrun.main import app; import json; json.dump(app.openapi(), open('openapi.json','w'))"
    cd ../frontend && pnpm gen:api

## Configuration

All settings are environment variables with the prefix `STUDYRUN_`.

| Variable | Default | Meaning |
| --- | --- | --- |
| `STUDYRUN_DATABASE_URL` | `postgresql+asyncpg://studyrun:studyrun@localhost:5432/studyrun` | Database connection |
| `STUDYRUN_ANTHROPIC_API_KEY` | empty | Claude API key |
| `STUDYRUN_LOG_LEVEL` | `INFO` | Log level |
| `STUDYRUN_TIMEZONE` | `Europe/Berlin` | Defines "today" and "this month" for runs and budgets |
| `STUDYRUN_WORKER_ENABLED` | `true` | Run the generation worker in the API process |
| `STUDYRUN_MODEL_GENERATE` | `claude-opus-5-5` | Model for item generation |
| `STUDYRUN_MODEL_VERIFY` | `claude-sonnet-5-5` | Model for item verification |
| `STUDYRUN_MODEL_GRADE` | `claude-opus-5-5` | Model for grading answers, and for reading sample exams and writing exam task variants |
| `STUDYRUN_DAILY_AI_CAP_USD` | `0.50` | Daily spend cap for grading question answers |
| `STUDYRUN_DAILY_EXAM_CAP_USD` | `2.00` | Daily spend cap for grading exam practice answers |
| `STUDYRUN_GENERATION_DAILY_BUDGET_USD` | `10.00` | Daily spend cap for generation and verification, including reading sample exams and writing exam task variants |
| `STUDYRUN_GENERATION_CONFIRM_USD` | `5.00` | Estimated cost above which generation needs confirmation |
| `STUDYRUN_GENERATION_ESTIMATE_USD_PER_PAGE` | `0.025` | Cost estimate per booklet page |
| `STUDYRUN_GENERATION_MAX_IN_FLIGHT` | `3` | Chapters with an open batch at once |
| `STUDYRUN_RUN_REVIEW_CAP` | `8` | Reviews per run |
| `STUDYRUN_RUN_NEW_ITEMS` | `4` | New items per run |
| `STUDYRUN_WEEKLY_GOAL_DAYS` | `4` | Seeds the study days per week (1 to 7) |
| `STUDYRUN_STUDY_MINUTES_PER_WEEK` | `360` | Seeds the weekly study time in minutes (60 to 3000) |
| `STUDYRUN_REVIEW_FACTOR` | `4` | Reviews per new item over its first weeks; the study time is split by `1 + factor` to get the daily target of new items |
| `STUDYRUN_MAX_CHAPTER_PAGES` | `40` | Chapters longer than this are split into windows |
| `STUDYRUN_CHAPTER_WINDOW_PAGES` | `15` | Window size for split chapters |
| `STUDYRUN_UPLOAD_MAX_BYTES` | `52428800` | Largest accepted upload (50 MiB) |
| `STUDYRUN_EXAM_UPLOAD_MAX_BYTES` | `10485760` | Largest sample exam or marking guide PDF (10 MiB) |
| `STUDYRUN_EXAM_MAX_PAGES` | `100` | Most pages of sample exam and marking guide together |
| `STUDYRUN_ANSWER_MAX_PAGES` | `10` | Most photographed pages per exam answer |
| `STUDYRUN_ANSWER_IMAGE_MAX_BYTES` | `3145728` | Largest photographed page (3 MiB) |
| `STUDYRUN_ANSWER_TOTAL_MAX_BYTES` | `20971520` | Largest total of an answer's photos (20 MiB); the API takes at most 32 MB per request |

`STUDYRUN_WEEKLY_GOAL_DAYS` and `STUDYRUN_STUDY_MINUTES_PER_WEEK` only seed the preferences
row the first time it is needed. After that, the weekly study time and study days set on
the plan page win, and changing the environment has no effect.

The caps above only count calls studyrun has recorded. When a batch submission times out
and is retried, the first attempt can still have created a batch that studyrun never
records, so set a spend limit in the Anthropic Console as the backstop.

## Deployment

Releases publish `ghcr.io/paul-wtf/studyrun-backend` and `ghcr.io/paul-wtf/studyrun-frontend`
and the chart at `https://paul-wtf.github.io/studyrun`. The chart does not create credentials: `secrets.existingSecret` is required and must name a
Secret with `STUDYRUN_DATABASE_URL` and `STUDYRUN_ANTHROPIC_API_KEY` (the migration hook
runs before release resources exist, so the Secret has to be there already).
The backend runs as a single replica with the `Recreate` strategy because the worker must
not run twice. The Ingress is off by default: route `/api` to the backend service (port
8080) and everything else to the frontend service (port 80).
