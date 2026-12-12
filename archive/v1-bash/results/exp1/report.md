# Experiment exp1

Design `alu8`, budget 6 evaluations (used 6), delay limit 30.
Model calls this run: 3.

| # | Source | Status | Equivalent | Cells | Area | Delay | Feasible | Recipe |
|---|---|---|---|---|---|---|---|---|
| 1 | approved:area | OK | PASS | 275 | 462.50 | 29.40 | yes | `dch; map -a` |
| 2 | approved:balanced | OK | PASS | 304 | 519.00 | 22.60 | yes | `balance; rewrite; refactor; balance; rewrite -z; refactor -z; balance; map` |
| 3 | approved:delay | OK | PASS | 314 | 529.00 | 19.60 | yes | `dch; if -g; strash; dch; map` |
| 4 | model | OK | PASS | 270 | 456.00 | 28.60 | yes | `dch; if -g; strash; dch; dc2; map -a` |
| 5 | model | OK | PASS | 280 | 465.00 | 26.00 | yes | `dch; if -g; strash; dch; dc2; balance; map -a` |
| 6 | model | OK | PASS | 288 | 469.00 | 25.80 | yes | `dch; if -g; strash; dch; dc2; refactor -z; balance; map -a` |

## Pareto front (equivalent and feasible; fewer cells vs lower delay)

| # | Source | Cells | Delay | Area | Recipe |
|---|---|---|---|---|---|
| 4 | model | 270 | 28.60 | 456.00 | `dch; if -g; strash; dch; dc2; map -a` |
| 5 | model | 280 | 26.00 | 465.00 | `dch; if -g; strash; dch; dc2; balance; map -a` |
| 6 | model | 288 | 25.80 | 469.00 | `dch; if -g; strash; dch; dc2; refactor -z; balance; map -a` |
| 2 | approved:balanced | 304 | 22.60 | 519.00 | `balance; rewrite; refactor; balance; rewrite -z; refactor -z; balance; map` |
| 3 | approved:delay | 314 | 19.60 | 529.00 | `dch; if -g; strash; dch; map` |
