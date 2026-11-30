# studyrun: plan the whole course

Date: 2026-12-01
Status: approved 2026-12-01

## Why

The planner only schedules subjects that already have booklets. Nine of
Paul's fourteen subjects have none yet, so the planner gave all of his study
time to the five subjects with material until the end of 2027 and showed five
comfortable dates. A simulation with an estimate for the missing subjects
showed that at 6 hours a week six of fourteen exams would not fit before the
course ends (2028-09-30), and that about 10 hours would be needed. The plan
page should say that on its own.

## Goals

- Subjects without (complete) material count in the plan with an estimated
  number of items, so their study time is reserved.
- The planner knows when the course ends and only proposes sittings up to
  that date.
- Where the published exam plan stops, the planner assumes further sittings
  that follow last year's pattern and marks them as assumed.
- The plan page says whether all exams fit before the course ends, names the
  ones that don't, and states the weekly study time that would make them fit.

## Non-goals

- Retake buffers (planning a second attempt per subject).
- Changing the study order rule (one subject at a time).

## Design

- **Expected booklets.** `subjects.expected_booklets` (nullable int,
  editable on the subject page as "Erwartete Hefte"). Missing booklets =
  `max(0, expected − uploaded)`. When it is null, a subject without any
  booklet expects the default (the mean booklet count of subjects that have
  booklets, rounded, at least 1; 3 if no subject has any), and a subject with
  booklets is taken as complete.
- **Estimated effort.** `effort = unlearned items + pending pages × 2 +
  missing booklets × items_per_booklet`, where `items_per_booklet` is the
  mean number of active items per booklet over booklets whose chapters are
  all done (fallback 200). A subject with any estimated share is marked
  `estimated` in the plan. Subjects without booklets are now planned like any
  other (no more `no_material` state); the conflict note becomes a hint
  "Geschätzt: noch kein Heft – x Fragen angenommen".
- **Course end.** `preferences.course_end` (nullable date, editable on the
  plan page as "Lehrgangsende"). Default: the last semester's start plus the
  length of the semester before it, minus one day (2028-09-30 for L21).
  Sittings after the course end are not proposed; a subject that doesn't fit
  gets the conflict kind `after_course_end` ("Passt nicht bis zum
  Lehrgangsende").
- **Assumed sittings.** For each subject, the published sittings from the
  last 12 months of the published plan are shifted by 52 weeks, repeatedly,
  until the course end. They carry `assumed: true` in the plan entry and the
  UI shows "voraussichtlich, noch nicht veröffentlicht". Registration
  deadlines on assumed sittings are shown the same way.
- **Fit summary.** `PlanOut.fit = {fits: bool, course_end, missing:
  [subject names], needed_minutes_per_week: int | null}`. The needed time is
  found by bisection over the pace (the planner is pure and cheap): the
  smallest study time in 30-minute steps, up to 30 hours, at which no subject
  is left after the course end; null if even that doesn't fit. Uses the
  preferences' study days to turn minutes into pace.
- **Daily run.** Subjects in the plan order without items are skipped (a
  run never stalls on an estimated subject).

## Calls I made

- The default expected booklet count is the mean over subjects with
  booklets (3 today). Cost if wrong: the estimate is off until Paul sets the
  real number per subject.
- Assumed sittings repeat the last year's dates 52 weeks later. Cost if
  wrong: an assumed date moves when the real plan is imported; the plan
  re-plans.
- The fit check considers sittings up to the course end only; whether the
  DAA allows exams after the course end is open, and the course end is
  editable.
