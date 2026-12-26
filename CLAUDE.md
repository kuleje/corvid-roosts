# corvid-roosts

Counts sleeping corvids in the observer's night photos and prepares answers for Warsaw's roost survey. `README.md`
explains the project. The observer is the person who took the photos and runs this. If `CLAUDE.local.md` exists, read
it too: it holds this machine's and this observer's details (ignored by git).

Flow: phone photos (`photo_dir` in `settings.toml`) -> `roost.py gate` (metadata only) -> evening worker
(`.trud/worker-prompt.md`) -> `reports/<id>/` -> the observer says yes or no. The job ends when the form closes,
31 Jan 2027 23:59.

## When the observer says yes to a report
1. Show them `reports/<id>/review.html` (marked photos and all answers) if they haven't seen it. Fill any `?` by asking.
   Record what they say with `.venv/bin/python roost.py answer <id> place=... coordinates="lat, lon"`.
2. Fill the city's form (linked from the page named in `README.md`) with `answers.json` -> `form`.
3. Submit only that report, only after their yes to its final answers. Never send test entries (`TEST-` reports).
4. After the confirmation page: `.venv/bin/python roost.py submitted <id>`. If they say no: `roost.py declined <id>`.

If several people went together, only one of them should report. Photo GPS shows where the observer stood, not the tree.
Form tips: it needs no sign-in, date as M/d/yyyy, check that every radio really got selected before Submit.
Coordinates and comments are optional.

Phones can give the camera only an approximate location (Android: a 2 km grid). `roost.py` rejects such coordinates.

`LOG.md` is the at-a-glance log, one line per evening. It is generated: never edit it, run `roost.py log`.
Reporting the same roost again is intended (the survey tracks whether birds return). It is shown as information
and suggested in the form's comments, never as a warning.

## Changing the code
- Tests: `.venv/bin/python test_roost.py`.
- This repository is meant to be public. No real photos, report contents, coordinates, dates or places of anyone's
  walks, names or home paths in code, tests, examples or notes. Personal things go in the ignored files:
  `settings.toml`, `CLAUDE.local.md`, `state/`, `reports/`.
