# Experiment exp3

Design `alu8`, budget 6 evaluations (used 6), delay limit 30.
Model calls this run: 3.

| # | Source | Status | Equivalent | Cells | Area | Delay | Feasible | Recipe |
|---|---|---|---|---|---|---|---|---|
| 1 | approved:area | OK | PASS | 275 | 462.50 | 29.40 | yes | `dch; map -a` |
| 2 | approved:balanced | OK | PASS | 304 | 519.00 | 22.60 | yes | `balance; rewrite; refactor; balance; rewrite -z; refactor -z; balance; map` |
| 3 | approved:delay | OK | PASS | 314 | 529.00 | 19.60 | yes | `dch; if -g; strash; dch; map` |
| 4 | model | OK | PASS | 275 | 462.00 | 35.00 | no | `dch; dc2; resub -K 8; rewrite -z; balance; map -a` |
| 5 | model | OK | PASS | 295 | 507.50 | 21.60 | yes | `dch; dc2; resub -K 8; rewrite -z; balance; map` |
| 6 | model | OK | PASS | 318 | 504.00 | 27.60 | yes | `dch; dc2; resub -K 8; rewrite -z; balance; if -g; map -a` |

## Pareto front (equivalent and feasible; fewer cells vs lower delay)

| # | Source | Cells | Delay | Area | Recipe |
|---|---|---|---|---|---|
| 1 | approved:area | 275 | 29.40 | 462.50 | `dch; map -a` |
| 5 | model | 295 | 21.60 | 507.50 | `dch; dc2; resub -K 8; rewrite -z; balance; map` |
| 3 | approved:delay | 314 | 19.60 | 529.00 | `dch; if -g; strash; dch; map` |
