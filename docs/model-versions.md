# Model versions

Newest first. One row per deploy that can change an answer; `MODEL_RELEASE` in `modal/app.py`
is the top row.

| version | live from | what changed | species, 224 test photos | counting, 997 labelled photos | EggIC log |
|---|---|---|---|---|---|
| 1.0 | 2026-12-28 | a trust score decides when the count is `unsure` | names 190, none wrong | 490 of the 592 with 8 or fewer cases answered; 14 of 491 answers wrong | AL |
| before 1.0 | November 2026 | the old `unsure` rules | the same | 524 of 592 answered; 40 of 533 wrong | AF |
