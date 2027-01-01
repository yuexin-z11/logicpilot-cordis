# LogicPilot benchmark plan

Goal: a recipe-search harness that, under a fair and frozen evaluation, beats the published
recipe-search tools it is compared with (FlowTune and BOiLS), and proves that every result it
reports is functionally equivalent to the input design.

This document records what each comparator really does (read from its code, not only its
paper), what was verified on this machine, why paper numbers cannot be reused, and the protocol
and roadmap the project builds on.

## 1. The three starting points

| | LogicPilot GEPA 0.1.0 (starter) | BOiLS (Huawei, DATE 2022) | FlowTune (Utah, TCAD 2022) |
|---|---|---|---|
| Search method | GEPA candidate loop; offline mode replays 5 fixed proposals, live mode asks a model (at most 5 calls) | Gaussian process with a sub-sequence string kernel, expected improvement, trust-region local search | multi-stage UCB1 multi-armed bandit, built into ABC as the `ftune` command |
| What is optimised | one recipe shared by all designs (train / validation / sealed holdout) | one sequence per circuit | one flow per circuit (per stage) |
| Operations | 8: `balance rewrite rewrite -z refactor refactor -z resub dc2 dch` | 11 (`extended`): `rewrite rewrite -z refactor refactor -z resub resub -z balance fraig &sopb &blut &dsdb` | 6 by default: `rewrite rewrite -z refactor refactor -z "resub -K 8" dc2` (custom set via `-C`) |
| Recipe length | 1 to 10 | 20 | `-r` repeats x 6 operations (12 to 24 typical) |
| Mapper / metric | `if -K 4`; LUT count and LUT depth | `if -K 6` in the paper (`-K 4` in the README example); LUT count and levels | LUT target `t=4` scores after `ifraig; scorr; dc2; dch -f; if -K 6; mfs2; lutpack -S 1`, so its LUT numbers include extra post-mapping work |
| Objective | `1 / (1 + luts + 2 * depth)`, averaged over designs | QoR = luts/luts(resyn2) + levels/levels(resyn2), minimised | one metric per run (nodes, levels, LUTs, delay, area, clauses) |
| Budget | 28 evaluations in total | 200 per circuit (20 random initial), 5 seeds | arms x samples x iterations x stages (paper: 60 iterations, 5 stage/iteration splits) |
| Benchmarks | 6 tiny Verilog circuits (7 to 56 LUTs) | EPFL arithmetic (10 circuits) | VTR: bfly, dscg, fir, ode, or1200, syn2 (sequential, with latches) |
| Equivalence check | ABC `cec` and Yosys SAT miter, both required | none | none |
| Stack | Python 3.12 standard library + `gepa==0.1.4` | Python 3.7, torch 1.7 + CUDA 11, gpytorch, `abc_py` | patched ABC built with cmake + OpenMP |

Source locations: BOiLS `core/action_space.py`, `core/utils/build_in_seq/main.py` (resyn2),
`core/sessions/utils.py`; FlowTune `src/src/base/abc/abcBayestune.cpp` (`default_options`,
`abc_stats_commmands`, `bayes_flow_tune`).

## 2. Verified on this machine (2026-12-11)

Environment: WSL2 Linux, 20 cores, 15 GB RAM, Yosys 0.52, `yosys-abc` from Yosys 0.52,
Icarus Verilog, Python 3.14.

| Check | Result |
|---|---|
| starter `smoke` and `baseline` | pass; all three baselines give 8 LUTs, depth 3, both proofs pass |
| starter unit tests (`tests/test_logicpilot.py`) | 7 / 7 pass (with `gepa==0.1.4` in a venv) |
| starter offline GEPA run | reproduces `VERIFICATION.md` exactly: validation 0.043651 -> 0.049359, holdout gate fails, 3.4 s |
| archived v1 bash harness (`archive/v1-bash/test-synth.sh`) | 82 / 82 checks pass from the archive folder |
| BOiLS README sanity check (`sqrt`, `balance; rewrite -z; if -K 6`) | expects `nd = 4005`; this ABC gives `nd = 4572` (same `lev = 1023`) |
| EPFL fetch (`scripts/fetch-epfl.sh`) | 20 circuits at a pinned commit, all sha256 match |
| FlowTune build (`scripts/build-flowtune.sh`, commit `19d95ed`) | builds in about 1.5 min on 20 cores; needs `-DCMAKE_POLICY_VERSION_MINIMUM=3.5` for cmake 4 and `ABC_USE_NO_READLINE=1` |
| FlowTune smoke run (`ftune -d adder.aig -r 1 -t 4 -p 1 -i 2 -s 2`) | best flow 243 LUTs / 51 levels; replaying that flow through `yosys-abc` gives 243 / 51 with plain `if -K 6` and with FlowTune's own post-processing; `resyn2` gives 257 / 51 |

The `sqrt` mismatch shows the ABC version changes the numbers, so paper results cannot be
compared with ours. Every comparator has to run through the same evaluator.

Cost of one evaluation on the EPFL suite (`resyn2; if -K 6`), and of one ABC `cec` proof:

| Design | AIG ANDs | 6-LUTs | Levels | Eval (s) | CEC (s) |
|---|---:|---:|---:|---:|---:|
| adder | 1020 | 257 | 51 | 0.1 | 0.1 |
| bar | 3336 | 512 | 4 | 0.1 | 0.3 |
| div | 57247 | 9924 | 858 | 1.9 | 47.7 |
| hyp | 214335 | 44333 | 4191 | 23.7 | 259.3 |
| log2 | 32060 | 8063 | 71 | 2.2 | 16.1 |
| max | 2865 | 777 | 41 | 0.1 | 0.2 |
| multiplier | 27062 | 5917 | 53 | 1.5 | 3.0 |
| sin | 5416 | 1454 | 36 | 0.3 | 1.4 |
| sqrt | 24618 | 4620 | 1005 | 1.4 | 2.3 |
| square | 18484 | 3950 | 50 | 1.2 | 4.4 |
| arbiter | 11839 | 2722 | 18 | 0.3 | 0.2 |
| cavlc | 693 | 121 | 4 | 0.1 | 0.1 |
| ctrl | 174 | 29 | 2 | 0.0 | 0.0 |
| dec | 304 | 287 | 2 | 0.0 | 0.0 |
| i2c | 1342 | 322 | 4 | 0.1 | 0.1 |
| int2float | 260 | 48 | 3 | 0.1 | 0.0 |
| mem_ctrl | 46836 | 11772 | 25 | 1.6 | 6.8 |
| priority | 978 | 182 | 27 | 0.1 | 0.1 |
| router | 257 | 84 | 5 | 0.0 | 0.0 |
| voter | 13758 | 1785 | 13 | 0.7 | 2.4 |

All 20 proofs reported `Networks are equivalent`. Without `hyp`, one 10-step `resyn2`
evaluation averages about 0.6 s; 20-step recipes cost roughly twice that. So 200 evaluations take
about 2 to 4 minutes per design, method and seed, and 19 designs x 5 seeds x 4 methods is about
13 to 26 CPU-hours, or 1 to 2 hours on 20 cores. `hyp` alone is about 80 minutes per run and
belongs in a separate large tier.

FlowTune's flows are written to `<design>.script` and can be replayed exactly. Note that
`ftune` shells out to `abc -c`, so its build folder must come first on `PATH`, and it writes
temporary files into the current folder, so each run needs its own working folder.

Not yet verified: running original BOiLS (HEBO commit `7763614`; needs the old Python 3.7 /
torch 1.7 / CUDA stack and `abc_py`, best in a pinned container).

## 3. Fair comparison protocol

1. **Frozen evaluator.** One ABC binary (`yosys-abc`, Yosys 0.52), one input file per design
   (pinned by sha256), one command template:
   `read <design>.aig; strash; <recipe>; if -K 6; print_stats` (`-K 4` as a secondary
   setting). Every method only emits recipes; LogicPilot measures them all.
2. **Native search, shared measurement.** FlowTune and BOiLS run their own search; every
   recipe they evaluate is replayed through the frozen evaluator and counted. FlowTune's
   `mfs2; lutpack` post-processing is not part of the shared metric.
3. **Matched budgets.** Report at 25, 50, 100 and 200 unique evaluations per design, counting
   failures and timeouts. Model calls are reported separately and never replace an evaluation.
4. **Objective.** BOiLS QoR against `resyn2`, minimised, plus the full LUT / level Pareto front.
   The starter's `1 / (1 + luts + 2 * depth)` is dropped because large designs dominate its
   average.
5. **Proofs.** Every recipe that is reported, promoted or placed on a Pareto front must pass
   ABC `cec` against the original AIG; the Yosys SAT miter runs where it finishes inside the
   time limit, and its result (`pass`, `fail`, `undecided`) is recorded, never assumed.
6. **Seeds and statistics.** 5 seeds per method and design; report median and spread, and
   evaluations needed to reach 97.5% of the best QoR found (the BOiLS sample-efficiency
   measure).
7. **Two tracks.**
   - Track A, per-design tuning: the head-to-head with BOiLS and FlowTune.
   - Track B, transfer: a recipe learned on training families is applied unchanged to
     held-out families (zero extra evaluations), using group-disjoint splits as the starter
     and SOURCES.md recommend. Baselines take their best training recipe.
8. **Action-space control.** Run once with each method's native operation set and once with a
   shared set, so a win can be attributed to search quality rather than to extra operations.

## 4. Where LogicPilot can plausibly win (hypotheses to test, not claims)

- **Low budgets.** BOiLS spends its first 20 evaluations on random sequences, and FlowTune
  spends its first round sampling every arm. A model that proposes informed recipes (for
  example `dch`, `dc2`, `if -g` combinations) may lead at 25 to 50 evaluations.
- **Batch proposals.** One model call can return several recipes, so the call budget and the
  evaluation budget are separate.
- **Transfer (track B).** BOiLS and FlowTune restart from scratch on every design.
- **Verified results.** Neither comparator checks equivalence; the proof pass rate is reported
  for every method.

## 5. Starter gaps to fix while building on it

| Gap | Where |
|---|---|
| only Verilog input through Yosys; the EPFL suite needs an AIGER/BLIF path | `logicpilot/synthesis.py:187` |
| mapper fixed at `if -K 4` | `logicpilot/synthesis.py:195` |
| recipe length capped at 10 (BOiLS uses 20) | `logicpilot/synthesis.py:47` |
| every tool step has a 45 s timeout; `div` CEC takes 48 s and `hyp` 259 s | `logicpilot/synthesis.py:81` |
| a proof timeout is reported as a failed proof, not as `undecided` | `logicpilot/synthesis.py:92`, `:202` |
| score averages raw counts, so large designs dominate | `logicpilot/optimize.py:60` |
| offline mode replays 5 fixed proposals, so it is not a search | `logicpilot/optimize.py:20` |
| evaluation count includes cache hits; unique tool runs are counted separately | `logicpilot/optimize.py:48` |
| `max_tokens` 240 allows one recipe per call | `logicpilot/optimize.py:104` |

## 6. Roadmap

Must have
1. Done (2026-12-11): `logicpilot/benchmark.py`, a frozen AIG evaluator. It reads checksum-
   verified EPFL AIGs, runs `strash; <recipe>; if -K k; print_stats` exactly like BOiLS's
   yosys-abc path, then proves the mapped BLIF with a separate `cec -T` run (pass / fail /
   undecided). Action spaces: `boils` (11 ops), `flowtune` (6 ops), `all` (13); recipes 1-64
   ops. CLI: `bench-eval`, `bench-reference`. Tests: `tests/test_benchmark.py`.
   Resyn2 reference with `if -K 6` (yosys-abc 0.52), all 20 proven:

   | design | LUT | lev | | design | LUT | lev |
   |---|---|---|---|---|---|---|
   | adder | 257 | 51 | | arbiter | 2722 | 18 |
   | bar | 512 | 4 | | cavlc | 121 | 4 |
   | div | 9924 | 858 | | ctrl | 29 | 2 |
   | hyp | 44333 | 4191 | | dec | 287 | 2 |
   | log2 | 8063 | 71 | | i2c | 322 | 4 |
   | max | 777 | 41 | | int2float | 48 | 3 |
   | multiplier | 5917 | 53 | | mem_ctrl | 11772 | 25 |
   | sin | 1454 | 36 | | priority | 182 | 27 |
   | sqrt | 4620 | 1005 | | router | 84 | 5 |
   | square | 3950 | 50 | | voter | 1785 | 13 |
2. Done (2026-12-12): `logicpilot/ledger.py`. A `Run` holds one search on one design with a
   hard budget of distinct recipes (repeats come from a cache for free; tool errors still
   spend). The resyn2 reference is evaluated once per run outside the budget. Every
   evaluation goes to `runs/<run_id>.jsonl` (header with the ABC binary hash and version, one
   line per evaluation, proof lines, summary). Proof modes: `best` (default; the search runs
   without proofs, then the best-QoR row is proven, falling back to the next if a proof fails),
   `front` (also the whole Pareto front), `all`, `none`. Proofs never spend budget. On sqrt at
   budget 25, proving a 6-point front took 337 s of a 762 s random run, hence the default.
3. Done (2026-12-12): `logicpilot/references.py` with `resyn2`, `random` (uniform length-20
   recipes) and `greedy` (append the best op per step). CLI: `bench-run`. Tests:
   `tests/test_ledger.py` (fake evaluator).
4. Done (2026-12-13): `logicpilot/campaign.py`. A campaign is methods x designs x seeds; each
   cell runs once at the largest budget, and the summary records the best proven result
   within the first 25/50/100/200 evaluations (anytime curve, so budgets come from one run).
   Settings are frozen in `runs/campaigns/<name>/config.json`, reruns resume missing cells,
   failed cells go to `errors.jsonl`, and cells run in parallel worker processes. Tiers:
   `fast` (12 designs under 0.5 s), `epfl` (19, no hyp), `all`. CLI: `bench-campaign`,
   `bench-report` (markdown tables: average per budget, then mean +- std per design).
   First campaign `trackA-fast` (12 fast designs, boils space, 5 seeds, all picks proven):

   | method | 25 | 50 | 100 | 200 |
   |---|---|---|---|---|
   | resyn2 | 2.0000 | 2.0000 | 2.0000 | 2.0000 |
   | random | 1.7241 | 1.7139 | 1.7027 | 1.6972 |
   | greedy | 1.7767 | 1.7428 | 1.7319 | 1.7319 |

   Random beats greedy at every budget; greedy plateaus after about 100 evaluations. bar and
   dec do not move from resyn2. Random on sin took ~30 min per run because random recipes
   inflate the AIG; 132 runs took 9.8 CPU-hours.

Should have
5. Done (2026-12-14): `logicpilot/flowtune.py` runs the real `ftune` (built by
   `scripts/build-flowtune.sh` into `third_party/FlowTune`) with `-t 4 -p 1 -r 3`. A shim
   `abc` first on PATH logs every flow ftune evaluates; ftune is killed once it starts more
   than `budget` evaluations, and the first `budget` flows are replayed through the frozen
   evaluator, so FlowTune gets exactly the same budget and metric as every other method.
   ftune never seeds its RNG, so seed 0 uses its default op order and other seeds pass a
   shuffled order through `-C` (aliases from a generated abc.rc). FlowTune scores flows with
   its own LUT-count script (`if -K 6; mfs2; lutpack`), uses its own 6-op space, and samples
   36 flows in round 0, then about 6 per round.
   Added to `trackA-fast` (60 runs, 6.1 CPU-hours, every pick proven):

   | method | 25 | 50 | 100 | 200 |
   |---|---|---|---|---|
   | random | 1.7241 | 1.7139 | 1.7027 | 1.6972 |
   | greedy | 1.7767 | 1.7428 | 1.7319 | 1.7319 |
   | flowtune | 1.9093 | 1.8972 | 1.8885 | 1.8846 |

   FlowTune wins i2c, int2float and router but loses badly where depth matters (adder,
   arbiter, max, priority): it optimises LUT count only and its 6 ops cannot cut depth the
   way balance, &dsdb and &sopb do.
   Control campaign `trackA-fast-ftspace`: random and greedy restricted to the flowtune
   space (same designs, seeds and budgets, every pick proven):

   | method | 25 | 50 | 100 | 200 |
   |---|---|---|---|---|
   | random (flowtune ops) | 1.8966 | 1.8899 | 1.8838 | 1.8769 |
   | greedy (flowtune ops) | 1.9432 | 1.9121 | 1.9121 | 1.9121 |
   | flowtune | 1.9093 | 1.8972 | 1.8885 | 1.8846 |
   | random (boils ops) | 1.7241 | 1.7139 | 1.7027 | 1.6972 |

   With the same 6 ops, FlowTune's bandit is no better than uniform random search (within
   0.01 at every budget). Almost all of its gap (about 0.18) comes from the action space,
   so the 11-op space is the bigger lever.
6. Done (2026-12-15): `logicpilot/boils.py`. `scripts/fetch-boils.sh` sparse-clones
   HEBO/BOiLS at `7763614`; `scripts/setup-boils-env.sh` builds a Python 3.8 venv (via uv,
   all under `third_party/`) with BOiLS's own pins: torch 1.7.1 (CPU build), gpytorch 1.4.1,
   numpy 1.20.2, scipy 1.6.2, tqdm 4.59.0. `logicpilot/boils_worker.py` runs BOiLS's
   `Optimizer` (Casmopolitan trust region + SSK kernel GP) with the paper's settings
   (`multiseq_boils_exp.sh`: length 20, 20 initial points, standardise, ARD, failtol 40,
   initial TR length 0.666 x 20, EI, extended 11-op space, objective both) and asks the main
   process to score each suggestion over a JSON-lines pipe; the score is our QoR, which is
   the same formula as BOiLS's objective "both". BOiLS gets exactly `budget` suggestions.
   `sentence_transformers` is stubbed because only the optional s-bert kernel uses it.
   Cost: about 20 s per GP step at 20-30 points when run alone; with 16 runs in parallel on
   20 logical CPUs, steps take 200-330 s by 40 points and keep growing.
   Each worker holds one core at 100% and its memory grows with the data: 8 workers at about
   80 points filled the 15 GB machine and the run was killed with no finished cells. BOiLS
   therefore runs as its own campaign `trackA-fast-boils` (12 fast designs, 1 seed, 2 jobs)
   and is compared with seed 0 of the other methods.
   Run alone, it is still slow: a GP step takes about 35 min at 105 points, 55 min at 120 and
   100 min at 148, and each worker grows past 5 GB by 130 points. Full 200-evaluation runs
   are not practical on this machine, so each design is stopped once it passes 100
   evaluations and its 25/50/100 checkpoints are read from the ledger (arbiter is left to go
   further while memory lasts). Partial result (seed 0, BOiLS picks proven with `cec`, all 9
   pass; lower is better):

   | design | BOiLS 25 | pilot 25 | BOiLS 50 | pilot 50 | BOiLS 100 | pilot 100 |
   |---|---|---|---|---|---|---|
   | arbiter | **1.0134** | 1.0442 | **1.0045** | 1.0269 | 1.0027 | 1.0027 |
   | max | **1.4148** | 1.4381 | 1.4122 | **1.3647** | 1.3788 | **1.3608** |
   | sin | **1.9621** | 1.9986 | **1.9249** | 1.9885 | **1.9249** | 1.9418 |
   | mean | **1.4634** | 1.4936 | **1.4472** | 1.4600 | 1.4355 | **1.4351** |

   On these 3 designs BOiLS leads at 25 and 50 evaluations and the two are even at 100;
   3 designs and 1 seed are too few for a claim either way; these CPU runs are superseded.
   Speed-up (2026-12-24): most of that cost came from two lines in BOiLS's string kernel
   (`seq_kernel_fast.py`, `FastStringKernel.forward`) that copy the whole recipe set once per
   pair, so time and memory grow as n^3 (a 6.6 GB allocation per kernel call at 200 points).
   `scripts/boils-kernel.patch` indexes the rows directly; `scripts/fetch-boils.sh` applies
   it. The kernel output is bit-identical (`torch.equal` on 25x25, 25x7 and 40x40 cases).
   BOiLS also draws from Python's `random` in its local search without seeding it, so two
   runs with one seed split at suggestion 21; the worker now seeds `random` as well (a
   departure from BOiLS's own seeding, made so a cell repeats like every other method's).
   Each BOiLS ledger's `external` note records `kernel_patch` and `random_seeded`. BOiLS
   still ran on CPU with one thread and torch 1.7.1 at first, but CPU workers still grew past
   3 GB by about 130 points and 3 of 6 were killed for memory (`trackA-fast-boils-200`,
   stopped). BOiLS therefore runs on the GPU (RTX 3080 Ti laptop, 16 GB), as the BOiLS authors
   did: `BOILS_TORCH` in `scripts/setup-boils-env.sh` picks the torch build and
   `LOGICPILOT_BOILS_DEVICE` the CUDA device; each ledger note records the device and venv.
   One step alone takes 127 s at 100 points and 295 s at 200 with BOiLS's own GPU pin
   (torch 1.7.1+cu110), and 59 s / 187 s with torch 1.13.1+cu117 (gpytorch 1.4.1 unchanged),
   so the campaign `trackA-fast-boils-gpu` uses 1.13.1, 3 jobs (about 2.9 GB of host memory
   each; the GPU is busy at 3). The partial CPU runs above are superseded by it.
   Status (2026-12-31): `trackA-fast-boils-gpu` is still running; its results are not in yet.
   At about 175 points the 3 runs filled 15.5 of the GPU's 16 GB and steps went from about
   330 s to over 9 hours (likely spilling to shared system memory under WSL). The `max` run
   was stopped at 174 evaluations and will rerun from 0; with 2 large runs left, steps were
   back to about 290 s. Runs now start at different times, so they do not all reach 200
   points together. GPU results so far (seed 0, every pick proven with `cec`):

   | design | BOiLS 25 | BOiLS 50 | BOiLS 100 | BOiLS 200 | pilot 200 | random 200 |
   |---|---|---|---|---|---|---|
   | arbiter | 1.0134 | 1.0056 | 1.0027 | 1.0027 | 1.0027 | 1.0027 |
   | sin (199 evals) | 1.9538 | 1.9407 | 1.9380 | 1.9380 | 1.9418 | 1.9614 |
| bar (194 evals) | 2.0 | 2.0 | 2.0 | 2.0 | 2.0 | 2.0 |

   `sin` stopped after 199 of 200 evaluations with `CUBLAS_STATUS_EXECUTION_FAILED` inside
   the string kernel (GPU memory was at about 8 GB, so not the stall above). It is not
   rerun: its best has not changed since evaluation 89, so a 200th evaluation could only
   match or lower it. Its picks were proven by hand from the ledger (all pass) and saved in
   `sin-partial-proof.json` in the campaign folder; the campaign itself logs it as an error.
   The memory stall came back when `bar`, `adder` and `i2c` all passed about 170 points
   (14.7 GB, no step in about 5 hours), so `bar` was stopped at 194 evaluations. Every method
   scores 2.0 (resyn2 itself) on `bar`, so it is not rerun either; its pick is proven in
   `bar-partial-proof.json` (pass).
7. Done (2026-12-15; frozen at tag `pilot-v1`): `logicpilot/pilot.py`. `pilot` evaluates
   seed recipes (at most a quarter of the budget), fills an initial population of 10 with
   random recipes, then runs
   steady-state evolution on the best 8 (tournament of 3, one-point crossover 30%, 1-3 point
   mutations or an op move). At half budget it asks for refinements of the best 8. `pilot`
   seeds from a fixed library of 4 generic ABC scripts (resyn2 x2, resyn2 + DSD balancing,
   compress2, fraig + SOP/DSD balancing) and makes no model calls; `pilot-live` replaces both
   steps with one batched model call each (8 recipes per call, at most 2 calls, no retries;
   key read from `CORDIS_BASE_API_KEY` and never logged). Settings were fixed once and not
   tuned on these designs. Added to `trackA-fast` (60 runs, every pick proven, 0 errors):

   | method | 25 | 50 | 100 | 200 |
   |---|---|---|---|---|
   | random | 1.7241 | 1.7139 | 1.7027 | 1.6972 |
   | greedy | 1.7767 | 1.7428 | 1.7319 | 1.7319 |
   | flowtune | 1.9093 | 1.8972 | 1.8885 | 1.8846 |
   | pilot | **1.7119** | **1.6979** | **1.6863** | **1.6761** |

   Paired by design and seed (60 pairs), pilot vs random wins/losses/ties are 24/16/20 at
   25 evaluations (sign test p = 0.27), 32/11/17 at 50 (p = 0.002), 33/10/17 at 100
   (p = 0.0006) and 32/9/19 at 200 (p = 0.0004); vs FlowTune 37/11/12 at 200. Pilot is best
   on 7 of 12 designs at 200 (bar and dec tie at 2.0); FlowTune keeps i2c, int2float and
   router, random keeps arbiter. The early budget is where pilot is weakest, which is what
   the model's seed call is meant to fix. Next: the rest of the BOiLS results (see item 6),
   then a `pilot-live` campaign run by the key holder.

Stretch
8. Done (2026-12-17): `logicpilot/transfer.py`, Track B. A group evaluator maps one
   recipe on every training design and reports mean LUT and depth ratios to resyn2, so any
   Track A search (random, greedy, pilot, boils) runs unchanged and its QoR is the mean
   per-design QoR. Each checkpoint's best training recipe is then mapped and proven on every
   test design (unproven or failed designs count as resyn2, 2.0). Folds: `arith-to-control`
   (train adder, bar, max, sin; test the 10 control designs) and `control-to-arith` (train
   the 8 fast control designs; test the 9 arithmetic designs, hyp left out). Training runs
   without proofs; only test results are proven. CLI: `bench-transfer`; `bench-report`
   detects a Track B campaign. Smoke runs (pilot, 10 evaluations): arith-to-control test
   1.8131 in 91 s, control-to-arith test 1.8296 in 157 s, every test design proven. A
   transferred recipe can be worse than resyn2 on single designs (sqrt 2.87, int2float 2.17).
   Campaign `trackB` (random, greedy, pilot; 3 seeds; every test design proven, 0 unproven):

   | fold / method | test @25 | test @50 | test @100 | test @200 | train @200 |
   |---|---|---|---|---|---|
   | arith-to-control random | 1.8686 | 1.8815 | 1.8560 | 1.8367 | 1.7604 |
   | arith-to-control greedy | 1.9892 | 1.8987 | 1.8992 | 1.8727 | 1.7360 |
   | arith-to-control pilot | **1.8291** | **1.8146** | **1.7985** | **1.8074** | 1.7491 |
   | control-to-arith random | **2.0194** | **2.0589** | 2.2392 | 2.1045 | 1.7748 |
   | control-to-arith greedy | 2.0881 | 2.1680 | 2.0202 | 2.0330 | 1.7530 |
   | control-to-arith pilot | 2.0699 | 2.0958 | **2.0066** | **2.0273** | 1.7232 |

   Arithmetic -> control transfers: pilot is best at every budget and beats resyn2 by about
   0.19, though cavlc and int2float get worse than resyn2 in every pilot run. Control ->
   arithmetic does not transfer: every method ends at or above resyn2 on average, because
   sqrt, sin, div and bar get worse; a better training score there buys nothing on test. A
   per-design safety check (keep resyn2 when the learned recipe is worse) would need one
   evaluation per test design, so it belongs to a separate, labelled variant.
9. `hyp` and VTR circuits in a large tier.
10. Done (2026-12-29), sprint pre-registered 2026-12-26 and amended the same day before any
   result was read:
   does a trace-driven search change beat the frozen pilot on designs whose traces it never
   saw?
   - Baseline: `pilot` frozen at tag `pilot-v1`; `logicpilot/pilot.py` is not edited. The
     `trackA-fast` report before any sprint run is kept in
     `docs/baselines/trackA-fast-pilot-v1.md`.
   - Change (one mechanism): `pilot-trace` calls the frozen `pilot()` unchanged and swaps only
     its seed proposer. Its 4 seeds come from traces instead of the 4 library scripts: for each
     training design take its best complete recipe (lowest QoR, ties broken by recipe text),
     sort those by QoR then design name, and keep the first 4 distinct ones.
   - Traces: ledgers of `pilot`, `random` and `greedy` runs in `trackA-fast` only (never the
     new methods' own runs), boils space, complete (20-op) recipes. Each run's ledger notes the
     source campaign, the training designs and every ledger file it read.
   - Unseen designs: the 12 fast designs split into arithmetic (adder, bar, max, sin) and
     control (the other 8); each design is searched with traces from the other family only, so
     its own traces and its family's are never read. Every design is a test design once.
   - Matched conditions: added as methods to `trackA-fast`, so evaluator, designs, seeds 0-4,
     budgets 25/50/100/200, recipe length 20, boils space and best-pick proofs are the same as
     for `pilot` and `random`; the trace input is the only difference.
   - Primary test: `pilot-trace` vs `pilot`, paired by design and seed (60 pairs), wins /
     losses / ties and a two-sided sign test on QoR at 100 evaluations, alpha 0.05. Outcomes:
     improvement (more wins, p < 0.05), no difference (p >= 0.05), harm (more losses,
     p < 0.05); all three are reported the same way.
   - Secondary: the same test at 25, 50 and 200; mean QoR per budget; the split by direction
     (arithmetic traces on control designs, and the reverse); and two further trace uses,
     each against `pilot` and `random`: `pilot-trace-mut` (library seeds; each mutated
     position draws its op from bigram counts of the top 10% of complete recipes per training
     design, add-one smoothing, with chance 0.5, else uniformly) and `pilot-trace-both` (trace
     seeds and trace mutations). A test checks that the mutation loop with no prior picks
     exactly `pilot`'s recipes. No setting is changed after results are seen; any later
     variant gets its own name and stated test.
   - Expected: Track B (item 8) transferred from arithmetic to control but not back, so the
     two directions may differ; bar and dec stay at 2.0 under every method and give ties.
   - Limits: the designs are unseen only in that a run never gets traces from its own family;
     they are the designs pilot was first reported on, and EPFL has only two families.
   - Amendment (2026-12-26): the first registration made the combined method the primary
     one. An independent plan for the same sprint argued for one mechanism so the result can
     be attributed; that is adopted here, with seeds-only as `pilot-trace`, ledger lists in
     each run, distinct seeds, the direction split and a saved baseline report. The primary
     budget (100) is unchanged. Runs started under the first registration were stopped about
     an hour in, before any result was read, and archived outside the campaign.
   - Result (2026-12-29; 180 runs, 0 errors, every pick proven): no difference. Primary test,
     `pilot-trace` vs `pilot` at 100 evaluations: 15 wins / 14 losses / 31 ties, sign test
     p = 1.00. Mean QoR (lower is better):

     | method | 25 | 50 | 100 | 200 |
     |---|---|---|---|---|
     | pilot (frozen) | 1.7119 | 1.6979 | 1.6863 | 1.6761 |
     | random | 1.7241 | 1.7139 | 1.7027 | 1.6972 |
     | pilot-trace | 1.7153 | 1.6983 | 1.6860 | 1.6736 |
     | pilot-trace-mut | 1.7098 | 1.6947 | 1.6842 | 1.6747 |
     | pilot-trace-both | 1.7138 | 1.6990 | 1.6815 | 1.6712 |

     Against `pilot` (wins/losses/ties, p): `pilot-trace` 12/17/31 (0.46) at 25, 15/17/28
     (0.86) at 50, 17/15/28 (0.86) at 200; `pilot-trace-mut` 21/16/23 (0.51), 25/16/19
     (0.21), 25/17/18 (0.28), 20/26/14 (0.46) at 25/50/100/200; `pilot-trace-both` 20/24/16
     (0.65), 21/24/15 (0.77), 22/18/20 (0.64), 21/22/17 (1.00). None is significant. All three
     still beat `random` from 50 evaluations on (p <= 0.012), as `pilot` does.
     By direction, `pilot-trace` vs `pilot`: arithmetic traces on control designs 5/14/21
     (p = 0.064) at 25, 9/10/21 at 100, 11/11/18 at 200; control traces on arithmetic designs
     7/3/10 at 25 and 6/4/10 at 100 (p >= 0.34). The early-budget lean against trace seeds on
     control designs is not significant and is gone by 100.
     Reading: on these designs, other-family traces used as seeds, as a mutation bias, or both
     do not change pilot's results at matched budgets. The many ties suggest pilot's search
     reaches the same best recipes from either start. Limits as stated above (two families,
     12 designs, one trace source).

## 7. Brief

The only instruction received is: make this harness better than BOiLS and FlowTune. There is
no separate ruling on the Cordis release or the per-run call budget, so the defaults below apply
until told otherwise.

## 8. Decisions

- Harness identity: the new work uses `cgh_016189e2-19b7-44f7-be22-d1c8616639d0`
  (`logicpilot-gepa`, from `harness-identity.json`), which was issued personally with the
  starter package. The earlier harness `cgh_61c9ad14-...` (versions 0.0.1 to 0.0.9) belongs to
  the archived v1 work only and is not evolved further.
- "Better" means: lower BOiLS QoR (LUT/LUT_resyn2 + lev/lev_resyn2) than BOiLS and FlowTune at
  the same evaluation budget on the same frozen evaluator, with every reported result proven
  equivalent, averaged over 5 seeds.
- Cordis release: the search and evaluator stay plain Python and do not depend on a Cordis
  version; only the evolve wrapper touches Cordis, and it uses whatever is installed.
- Model calls: at most 2 per run (shared class budget); one call returns a batch of recipes.
