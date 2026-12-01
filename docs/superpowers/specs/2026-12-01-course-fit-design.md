# studyrun: plan the whole course

Date: 2026-12-01
Status: approved 2026-12-01, amended after review the same day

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
  all done and that have at least one active item (fallback 200). A subject
  with any estimated share is marked `estimated` in the plan. Subjects
  without booklets are now planned like any other (no more `no_material`
  state). The estimate shows on the subject's plan card ("geschätzt: x
  Fragen", with a hint to set "Erwartete Hefte"), not as a conflict.
- **Course end.** `preferences.course_end` (nullable date, editable on the
  plan page as "Lehrgangsende", after today and at most ten years ahead,
  German 422 otherwise). Default: the last semester's start plus the length
  of the semester before it, minus one day. When both starts fall on the same
  day of the month, the length is counted in months (2028-07-01 + 3 months −
  1 day = 2028-09-30 for L21); otherwise in days. With fewer than two
  semesters there is no default and no course-end check. Sittings after the
  course end are not proposed; a subject that doesn't fit gets the conflict
  kind `after_course_end` ("Passt nicht bis zum Lehrgangsende"). Registered
  or planned attempts after the course end are kept and flagged.
- **Assumed sittings.** For each subject, the published sittings from the
  last 12 months of the published plan are shifted by 52 weeks, repeatedly,
  until the course end. They carry `assumed_sitting: true` in the plan entry
  and the UI shows "voraussichtlicher Termin, noch nicht veröffentlicht".
  Their registration deadline reads "Anmeldung voraussichtlich bis …", they
  get no "Angemeldet" button, and the home page leaves them out of its
  upcoming deadlines. A course end close to `date.max` must not overflow.
- **Fit summary.** `PlanOut.fit = {fits, course_end, missing: [subject
  names], late_attempts: [subject names], study_minutes_per_week,
  needed_minutes_per_week, needed_pace_per_day, uses_measured_pace}`.
  `missing` holds open subjects without a feasible sitting up to the course
  end; `late_attempts` holds registered or planned attempts after it. Those
  need a new date, not more time, so they don't count for the search. The
  search plans at the preferences' pace `formula(m)` for every 30-minute step
  m from 60 to 3000 minutes (the range the preferences allow) and returns the
  smallest m at which `missing` is empty, with its pace; null if none fits,
  and null without a search when nothing is missing. The scan is linear: the
  planner gives each subject its earliest feasible sitting, so a faster pace
  can take a month another subject needs, and fitting is not monotone in
  pace. Because the candidates are absolute paces, the result doesn't depend
  on the current setting, and applying it gives the same suggestion again.
  When the plan runs on the measured pace, the banner names the measured and
  the needed pace. It offers "x Stunden pro Woche einstellen" only when the
  needed time is above the current setting. When less time than the current
  setting would fit without a measured pace, the banner says the order of
  sittings is the problem. Without a course end the banner is neutral rather
  than green.
- **Daily run.** Subjects in the plan order without items are skipped (a
  run never stalls on an estimated subject). Plan entries carry `has_items`,
  and the plan page's study focus skips entries without items.

## Calls I made

- The default expected booklet count is the mean over subjects with
  booklets (3 today). Cost if wrong: the estimate is off until Paul sets the
  real number per subject.
- Assumed sittings repeat the last year's dates 52 weeks later. Cost if
  wrong: an assumed date moves when the real plan is imported; the plan
  re-plans.
- The course end may lie at most ten years ahead. Cost if wrong: a longer
  course needs the limit raised.
- The fit check considers sittings up to the course end only; whether the
  DAA allows exams after the course end is open, and the course end is
  editable.
