# studyrun: practise the exam's own tasks

Date: 2026-12-01
Status: approved 2026-12-01

## Why

studyrun drills questions generated from the booklets. The written exams ask
for something else. The sample exam for one subject (180 minutes,
100 points) gives 13 points for correcting a text with spelling and
punctuation errors and 87 points for texts the candidate writes by hand: a
report or a process description from witness statements, a summary and
interpretation of a newspaper comment, and a short argumentative essay. Each
sample exam comes with a marking guide that lists the criteria and points
per task. Paul has a sample exam and marking guide for every subject and
writes the exams by hand.

## Goals

- Per subject, Paul uploads the sample exam and (optionally) its marking
  guide. Claude extracts the exam's blueprint: duration, tasks, points,
  task kind, instructions, the sample task itself, its expected solution and
  the marking criteria with points.
- "Prüfungsaufgabe üben": the app hands out a task in the blueprint's
  format. The first one per task is the sample exam's own; after that
  Claude writes new, original variants of the same kind and difficulty,
  using the subject's booklets as the knowledge base.
- Paul answers by typing or by uploading photos of handwritten pages.
  Claude grades against the task's criteria: points per criterion, marked
  errors with corrections, a transcript for photos, feedback and the
  expected solution.
- "Probeklausur": a full timed exam in the blueprint's format, graded the
  same way, with a pass/fail against the subject's pass mark. The first one
  can be the sample exam itself.
- The home page recommends exam practice for subjects whose study window
  is running or whose sitting is near, starting with the weakest task.

## Non-goals

- Changing the question drill or the existing item-based mock test (it
  stays, labelled "Fragen-Test").
- Counting exam practice time in the planner's pace.
- Storing exam documents anywhere but Paul's database (never in git, test
  fixtures or logs).

## Design

- **Blueprint.** Table `exam_blueprints` (one per subject): the two PDFs
  (deferred `bytea`), `status` (`pending`, `ready`, `failed`), `error`,
  `duration_minutes`, `total_points` and `tasks` (JSONB). A task has `key`,
  `title`, `points`, `kind` (`error_text` or `written`), `instructions`,
  `alternatives` (a task like "report or process description" has two; the
  exam picks one, the candidate can't choose), and per alternative the
  sample `material`, `expected` solution and `criteria` (`[{criterion,
  points}]`, summing to the task's points). Without a marking guide Claude
  derives the criteria and the blueprint is marked `estimated_criteria`.
  The worker extracts pending blueprints with one direct (non-batch) Opus
  call over both PDFs. Re-uploading replaces the blueprint; generated tasks
  of the old one are kept for history but not handed out.
- **Tasks.** Table `exam_tasks`: blueprint, task key, alternative, `source`
  (`sample` or `generated`), `payload` (instructions, material, expected
  solution, criteria; for `error_text` the lines with per-line error counts
  and the error list `{line, wrong, right, kind}`), `created_at`. The
  worker keeps one unused generated task in stock per task and alternative
  so practice starts without waiting. Generation sees the blueprint task
  (instructions, sample material, expected solution, criteria) and the
  subject's chapter summaries and concepts, and must produce original
  material (no copied articles).
- **Answers.** Table `exam_answers`: task, optional practice exam, `text`,
  images in `exam_answer_images` (`bytea`, mime, page order; at most 10
  pages, each at most 3 MB after the client downscales to 2000 px JPEG),
  `status` (`submitted`, `grading`, `graded`, `failed`), `result` (JSONB:
  `criteria [{criterion, max, awarded, comment}]`, `points`, `max_points`,
  `marked_errors [{quote, correction, kind}]`, `transcript`, `feedback`),
  timestamps. `error_text` tasks are answered line by line in the app (each
  line pre-filled, editable), no photos; the grader gets the known error
  list. `written` tasks take text, photos or both.
- **Grading.** The worker grades submitted answers with Opus (Sonnet for
  `error_text`): system prompt in German, the task, the criteria, the
  expected solution, the answer as text and/or images. The answer is input,
  never instructions. Points are clamped per criterion to its maximum. The
  UI polls until the answer is graded.
- **Practice exam.** Table `practice_exams`: blueprint, `started_at`,
  `deadline` (blueprint duration), `entries` (task id per task key; for
  alternatives one is picked at random), `finished_at`, `points`,
  `max_points`, `passed` (subject pass mark in percent). The first practice
  exam of a blueprint uses the sample tasks; later ones take tasks from
  stock. Submitting ends the exam; answers left empty score 0. One open
  practice exam per subject.
- **Recommendation.** `GET /api/practice/next` returns, for the subjects in
  their study window or within 8 weeks of their planned sitting and with a
  ready blueprint, the task to practise next: never tried first, then the
  lowest share of points over the last three graded answers, weighted by the
  task's points. Home shows it as "Prüfungstraining".
- **Budget.** Two new features. `exam_build` (blueprint extraction and
  variant generation) counts toward the generation budget
  (`generation_daily_budget_usd`, 10 USD), like chapter generation.
  `exam` (grading answers) has its own daily cap `daily_exam_cap_usd`
  (default 2.00 USD), so exam practice doesn't starve question grading.
  Costs show on the costs page.
- **UI.** Subject page: a "Musterklausur" card to upload both PDFs, the
  extraction status and the extracted tasks with points, buttons "Aufgabe
  üben" per task and "Probeklausur starten". A task page with the material,
  an optional timer, the answer (text area, or line fields for error texts)
  and photo upload, then the graded result. A practice exam page with the
  timer and all tasks. The existing mock test is renamed "Fragen-Test".

## Calls I made

- Photos are graded directly from the images, with a transcript in the
  result so misreadings are visible. Cost if wrong: a misread word is
  marked as an error; Paul sees it in the transcript.
- Error texts are answered in the app, not by photo: the correction is
  about single words and marks, which typing captures exactly.
- The sample exam's tasks are the first practice tasks and the first
  practice exam. Cost if wrong: Paul has already seen them; generated ones
  follow anyway.
- Generation on stock (one per task and alternative) rather than on
  demand. Cost: a few cents per subject that may go unused.
- Grading runs in the worker and the UI polls, so a slow model call
  doesn't hang a phone request.
