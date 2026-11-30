# studyrun: study time drives the pace

Date: 2026-11-30
Status: approved 2026-11-30

## Why

With Paul's 17 booklets the app generated about 3,700 items across four
subjects. The planner assumed 2.3 new items a day (four new items per run,
runs on four days a week) and studies one subject after the other, so
Englisch alone would take until July 2027 and Deutsch would only start in
2030. Every proposed sitting was far too late. The short run was meant to
make starting easy; it was never meant to cap how much Paul learns in a week.
He has 5 to 10 hours a week and wants to use 6 of them in studyrun.

## Goals

- A setting "Lernzeit pro Woche" (default 6 hours), editable in the app.
- From it, the app derives a daily target of new items per study day and uses
  it in two places: the daily intake of new material and the planner's pace.
- Runs stay short (same size as today). After a run, the app offers
  "Weiterlernen" while today's target is not reached, and the home screen
  shows today's progress against the target.

## Non-goals

- Measuring answer times per item. The estimate uses fixed minutes per item
  kind; the planner switches to the measured pace once there is enough
  history, as today.
- Changing how items are generated.

## Design

- **Setting.** A single-row `preferences` table with
  `study_minutes_per_week` (default 360) and `study_days_per_week` (default
  `weekly_goal_days`, 4). `GET/PUT /api/preferences`.
- **Daily target.** `new_per_study_day = budget_per_day / ((1 + review_factor) × avg_item_minutes)`, where
  `budget_per_day = study_minutes_per_week / study_days_per_week`,
  `review_factor = 4` (reviews per new item over its first weeks with FSRS at
  90 % retention), and `avg_item_minutes ≈ 1.0` from the item mix (mc 0.7,
  true/false 0.5, cloze 0.8, free 2.5, weighted by the generated mix).
  The mix gives about 1.05 minutes per item. At 6 hours and 4 days that is
  90 minutes per study day, so floor(90 / (5 × 1.045)) = 17 new items per
  study day, or about 9.7 per calendar day (17 × 4 / 7).
  The practice minutes per kind are the time for a quick answer with instant
  feedback. They differ from the mock exam's minutes (mc 1.5, true/false 1.0,
  cloze 2.0, free 6.0), which are the time budgeted per item under exam
  conditions to fill the exam's duration. The two serve different purposes
  and are not meant to match.
- **Intake.** Daily runs keep their size. New items (and chapter intros)
  stop for the day once today's new items reach the target; later runs that
  day bring reviews and pull-forward only. Today's new items are the items
  whose first answer falls on today's Berlin day, whatever the run kind.
  Answers in a mock exam are recorded like any other answer, so an item first
  seen in a mock exam counts toward today's new items and toward the measured
  pace.
- **Planner pace.** The fallback pace becomes the target per calendar day
  (`new_per_study_day × study_days_per_week / 7`) instead of
  `run_new_items × weekly_goal_days / 7`. The measured pace stays the source
  once it exists: items first seen in the last 28 days divided by the days
  since the first review (at most 28), once there are 7 study days.
- **UI.** The plan page shows the setting with an edit field and the derived
  pace. The home screen shows "Heute: x von N neuen Fragen". The run summary
  offers "Weiterlernen" when the target is open, and "Für heute geschafft"
  otherwise.

## Calls I made

- The per-kind minutes and the review factor are constants in config, not
  measured. Cost if wrong: the target is off until the measured pace takes
  over; one number to change.
- The study days per week default to the weekly goal (4).
