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
  At 6 hours and 4 days this gives about 18 new items per study day, or about
  10 per calendar day.
- **Intake.** Daily runs keep their size. New items (and chapter intros)
  stop for the day once today's new items reach the target; later runs that
  day bring reviews and pull-forward only.
- **Planner pace.** The fallback pace becomes the target per calendar day
  (`new_per_study_day × study_days_per_week / 7`) instead of
  `run_new_items × weekly_goal_days / 7`. The measured pace stays the source
  once it exists.
- **UI.** The plan page shows the setting with an edit field and the derived
  pace. The home screen shows "Heute: x von N neuen Fragen". The run summary
  offers "Weiterlernen" when the target is open, and "Für heute geschafft"
  otherwise.

## Calls I made

- The per-kind minutes and the review factor are constants in config, not
  measured. Cost if wrong: the target is off until the measured pace takes
  over; one number to change.
- The study days per week default to the weekly goal (4).
