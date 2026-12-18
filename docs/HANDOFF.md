# Handoff: where LogicPilot stands and how to pick it up

Last updated 2026-12-18 by the previous agent session. Read this first, then `docs/PLAN.md`
(protocol, every result table, roadmap) and `README.md` (commands).

## Goal

The project goal is a harness that beats BOiLS and FlowTune on their own benchmark.
"Better" means lower BOiLS QoR (LUT/LUT_resyn2 + depth/depth_resyn2, resyn2 = 2.0) on the
EPFL designs at the same evaluation budget, with the same frozen evaluator (yosys-abc 0.52,
`if -K 6`). Every reported result must be proven equivalent (`cec`), and every comparison
reports seeds.

## Done and merged on `main` (PRs #2-#8, repo yuexin-z11/logicpilot-cordis)

| step | what | where |
|---|---|---|
| 1-4 | frozen evaluator, budget ledger, reference searches, Track A campaigns | `logicpilot/benchmark.py`, `ledger.py`, `references.py`, `campaign.py` |
| 5 | FlowTune adapter (real `ftune` binary) | `logicpilot/flowtune.py`, `scripts/build-flowtune.sh` |
| 6 | BOiLS adapter (original optimizer, Python 3.8 venv) | `logicpilot/boils.py`, `boils_worker.py`, `scripts/fetch-boils.sh`, `scripts/setup-boils-env.sh` |
| 7 | `pilot`, our search (seeded evolution, optional 2 batched model calls in `pilot-live`) | `logicpilot/pilot.py` |
| 8 | Track B transfer (learn on one EPFL family, apply to the other) | `logicpilot/transfer.py` |

The Cordis agent skill is at `skills/logicpilot-gepa/SKILL.md`. `.apm/skills/logicpilot-gepa` is
a symlink to that folder, so APM still finds it.

## Results so far (12 fast EPFL designs, every pick proven)

Track A (`runs/campaigns/trackA-fast`, 5 seeds), mean QoR:

| method | 25 | 50 | 100 | 200 |
|---|---|---|---|---|
| random | 1.7241 | 1.7139 | 1.7027 | 1.6972 |
| greedy | 1.7767 | 1.7428 | 1.7319 | 1.7319 |
| flowtune | 1.9093 | 1.8972 | 1.8885 | 1.8846 |
| pilot | **1.7119** | **1.6979** | **1.6863** | **1.6761** |

- Pilot vs random, paired over 60 runs: sign test p = 0.0004 at 200 evaluations. Pilot vs
  FlowTune: 37 wins, 11 losses and 12 ties at 200.
- FlowTune's loss comes from its 6-op action space, not its search
  (`runs/campaigns/trackA-fast-ftspace`).
- Track B (`runs/campaigns/trackB`): arith -> control transfers, and pilot is best at every
  budget (1.8074 at 200). Control -> arith does not transfer for any method (all >= 2.0).

**Open question: does pilot beat BOiLS?** Unknown until the BOiLS runs below finish. Partial,
unproven numbers at about 87 evaluations: arbiter BOiLS 1.0027 vs pilot 1.0027, max BOiLS
1.3866 vs pilot 1.3608 (seed 0). BOiLS led early (at 25 evaluations) on arbiter, max and sin.

## What was running when the session ended

BOiLS is slow: each GP step takes 8-11 minutes by about 90 points and keeps growing, and
memory grows too. 8 or more workers twice filled the 15 GB machine and were killed. The agreed
plan (user approved on 2026-12-18) is therefore:

1. arbiter and max: BOiLS to 200 evaluations, seed 0, in campaign `trackA-fast-boils`
   (started 2026-12-17 19:56 UTC, at 87/200 when this note was written).
2. the other 10 fast designs: BOiLS to 100 evaluations (checkpoints 25/50/100), seed 0, in
   campaign `trackA-fast-boils100`, 2 at a time.

`runs/campaigns/trackA-fast-boils/driver.sh` (detached with setsid) waits for step 1, stops the
old campaign, then runs step 2. It logs to `runs/campaigns/trackA-fast-boils/driver.log` and
writes `ALL DONE` at the end. If the old campaign died first, it reruns arbiter and max in
`trackA-fast-boils200`. Expect about 3-4 days of awake machine time. Sleep only pauses the
runs; a shutdown or reboot kills them, and runs in progress restart from zero.

## How to check or restart

```bash
cd /mnt/d/Academia_Trial/Harness
scripts/resume-boils.sh status   # what is running, what is done, eval counts, last log lines
scripts/resume-boils.sh start    # restarts only the missing runs, detached; refuses if running
```

`start` skips designs that already have a finished run (in `trackA-fast-boils`,
`trackA-fast-boils200` or `trackA-fast-boils200-<design>`) and resumes `trackA-fast-boils100`.
Finished runs are in each campaign's `summaries.jsonl`. A run that was killed midway leaves a
partial ledger with no summary; it is redone from zero, and the partial ledger can be deleted.
`runs/` is gitignored, so results exist only on this machine.

## When BOiLS is done

1. `python3 -m logicpilot.cli bench-report --name trackA-fast-boils100` (and the 200-eval
   campaign that holds arbiter and max).
2. Compare BOiLS with seed 0 of pilot, random and FlowTune in `trackA-fast` at 25/50/100 (all
   12 designs) and at 200 (arbiter, max). Say plainly whether pilot wins, ties or loses.
3. Add the table to `docs/PLAN.md` item 6, then ask the user before committing (feature
   branch, PR, merge only when asked).

## Next ideas if pilot does not beat BOiLS early

- Pilot is weakest at 25 evaluations. `pilot-live` replaces the fixed seed library with one
  batched model call. Only the user can run it, because the API key lives in their terminal.
  See README "Pilot search". A 12 designs x 3 seeds campaign costs 72 calls.
- Remaining roadmap: step 9, the `hyp` and VTR circuits in a large tier.

## Rules the user set (keep them)

- Never write the course API key into any file, commit or log; it lives only in the user's
  terminal as `CORDIS_BASE_API_KEY`. The shared class budget is 10,000 DeepSeek + 10,000 GLM
  calls; use at most 2 calls per run and no retry loops.
- Commit, push, open PRs or merge only when the user asks. Use feature branches. Never add
  Claude or AI attribution; before pushing, check
  `git log --format='%an %ae %cn %ce%n%B' @{u}..HEAD | grep -i 'claude\|anthropic'` prints
  nothing. Commits use the repo-local identity already configured (`git config user.name`).
- Code comments: line comments only, lowercase, no trailing period, a one-line file header,
  function comments in third person with parameters in backticks.
- Keep the folder clean as you go (no `__pycache__`, no loose run files, delete merged local
  branches).
- No destructive actions. Do not edit signed Cordis files under `~/.local/share/cogentive/`.
