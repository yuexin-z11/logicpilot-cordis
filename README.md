# LogicPilot

LogicPilot searches for ABC logic-synthesis recipes under a fixed evaluation budget and proves
that every reported result is functionally equivalent to the input design. The project's aim is
to beat the published recipe-search tools [FlowTune](https://github.com/Yu-Maryland/FlowTune)
and [BOiLS](https://github.com/huawei-noah/HEBO/tree/master/BOiLS) in a fair, frozen,
matched-budget comparison.

The code base is the LogicPilot GEPA 0.1.0 starter (MIT, Cogentive Inc.), imported unchanged.
The comparison protocol, what was verified so far, and the roadmap are in
[docs/PLAN.md](docs/PLAN.md).

## Layout

| Path | Contents |
|---|---|
| `logicpilot/` | Verilog evaluator (`synthesis.py`), EPFL AIG evaluator (`benchmark.py`), CLI and MCP server (`cli.py`), GEPA search (`optimize.py`) |
| `fixtures/` | the starter's 6 small Verilog designs and their train / validation / holdout split |
| `benchmarks/epfl.sha256` | pinned list of the 20 EPFL circuits; `scripts/fetch-epfl.sh` downloads and checks them |
| `scripts/build-flowtune.sh` | clones FlowTune at a pinned commit and builds its ABC into `third_party/` (not committed) |
| `scripts/fetch-boils.sh`, `scripts/setup-boils-env.sh` | fetch BOiLS at a pinned commit, apply `scripts/boils-kernel.patch` (same output, far less time and memory) and build its Python 3.8 venv in `third_party/` (not committed) |
| `tests/` | unit tests (starter, evaluator, ledger, campaign, FlowTune, BOiLS, pilot, transfer, trace) |
| `skills/logicpilot-gepa/SKILL.md` | the Cordis agent skill (`.apm/skills/logicpilot-gepa` links here so APM still finds it) |
| `.apm/`, `apm.yml`, `apm.lock.yaml`, `harness-identity.json` | APM package and harness identity |
| `src/cordis.mjs`, `vendor/` | Cordis entry point and the vendored Cordis / Cosmokit libraries (MIT) |
| `docs/PLAN.md` | comparator analysis, verified results, benchmark protocol, roadmap |
| `docs/baselines/` | the `trackA-fast` report saved before the trace sprint (pilot frozen at tag `pilot-v1`) |
| `SOURCES.md`, `VERIFICATION.md`, `verification-report.json` | the starter's references and verification record |
| `archive/v1-bash/` | the earlier bash harness, its experiments and Cordis skill history (also tagged `v1-bash-harness`) |
| `docs/reference/` | local copies of the papers and course quick starts (not committed) |

## Requirements

Yosys 0.52 with `yosys-abc`, Icarus Verilog, Python 3.12 or newer, and for GEPA search
`gepa==0.1.4` in a dedicated environment. The Cordis commands need the course's Cordis release
with APM and its Node runtime. A `Dockerfile` builds a Linux EDA environment.

```sh
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

## Run the starter

```sh
python3 -B -m logicpilot.cli smoke
python3 -B -m logicpilot.cli baseline
python3 -B -m logicpilot.cli simulate
.venv/bin/python -B -m logicpilot.optimize --mode offline --out demo-gepa
.venv/bin/python -B -m unittest -q tests.test_logicpilot
```

Through APM and Cordis: `apm install --frozen`, then `apm run smoke`, `apm run baseline`,
`apm run simulate`.

## Fetch the EPFL benchmark suite

```sh
./scripts/fetch-epfl.sh
```

This downloads 20 circuits (10 arithmetic, 10 random control) from `lsils/benchmarks` at a
pinned commit into `benchmarks/epfl/` and checks every file against `benchmarks/epfl.sha256`.

## Evaluate an EPFL benchmark

`benchmark.py` evaluates a recipe on a pinned EPFL AIG the same way BOiLS does (`strash`, the
recipe, `if -K 6`, `print_stats`). It then proves the mapped netlist with ABC `cec`, and the
proof result is `pass`, `fail` or `undecided`. QoR is LUT/LUT_resyn2 + lev/lev_resyn2, so
resyn2 itself scores 2.0 and lower is better.

```bash
python3 -B -m logicpilot.cli bench-reference --design adder
python3 -B -m logicpilot.cli bench-eval --design adder --space boils sopb rewrite balance
```

Operation IDs: rewrite, rewrite-zero, refactor, refactor-zero, resub, resub-zero, balance,
fraig, sopb, blut, dsdb (the BOiLS set), plus resub-k8 and dc2 (FlowTune). Use `--no-proof` to
skip the proof, and `--k` to change the LUT size.

### Run a reference search

`bench-run` runs one search on one design within a fixed number of evaluations. It writes every
evaluation to `runs/<run_id>.jsonl` (gitignored) and proves the best result.

```bash
python3 -B -m logicpilot.cli bench-run --design adder --method random --budget 25 --seed 1
```

Methods: `resyn2`, `random`, `greedy`, `flowtune` (needs `scripts/build-flowtune.sh`; it
runs the real `ftune` and replays its flows under the same budget), `boils` (needs
`scripts/fetch-boils.sh` and `scripts/setup-boils-env.sh`; the original BOiLS optimizer
suggests every recipe in a pinned Python 3.8 venv, and LogicPilot scores it), `pilot` and
`pilot-live` (our search, below), and `pilot-trace`, `pilot-trace-mut`, `pilot-trace-both`
(trace-driven variants, below). Options:
`--space boils|flowtune|all`, `--length 20`, `--k 6`, `--proof best|front|all|none`.

### Pilot search

`pilot` (`logicpilot/pilot.py`) evaluates a few seed recipes, fills an initial population with
random recipes, then evolves the best 8 by point mutation, op moves and one-point crossover.
At half budget it asks for refinements of the best recipes. `pilot` takes its seeds from a
fixed library of generic ABC scripts and makes no model calls. `pilot-live` asks a model
instead: one batched call for 8 seed recipes and one for 8 refinements, at most 2 calls per
run with no retries; a failed call is logged and the search carries on. Set the endpoint in
your own terminal first (the key is read from the environment and never written anywhere):

```bash
export CORDIS_BASE_API_URL=https://...  CORDIS_BASE_MODEL=...  CORDIS_BASE_API_KEY=...
python3 -B -m logicpilot.cli bench-run --design adder --method pilot-live --budget 50
```

To run BOiLS's GP on a GPU, build a second venv with a CUDA torch and point the adapter at it:

```bash
BOILS_VENV=$PWD/third_party/boils-venv-gpu113 BOILS_TORCH="torch==1.13.1+cu117" \
  bash scripts/setup-boils-env.sh
export LOGICPILOT_BOILS_PYTHON=$PWD/third_party/boils-venv-gpu113/bin/python
export LOGICPILOT_BOILS_DEVICE=0
```

### Trace-driven pilot

`logicpilot/trace.py` reads the ledgers of `pilot`, `random` and `greedy` runs in campaign
`trackA-fast` for the designs of the other EPFL family (arithmetic or control), never the
searched design's own family. `pilot-trace` is the frozen `pilot` seeded with the best of those
recipes instead of the library scripts; `pilot-trace-mut` keeps the library seeds and draws
mutated ops from bigram counts of good trace recipes; `pilot-trace-both` does both. Each run's
ledger lists every trace ledger it read. Results are in `docs/PLAN.md` item 10.

### Run a Track A campaign

A campaign runs every method on every design for several seeds, and reports the best proven
QoR within 25/50/100/200 evaluations. Rerunning the same command resumes a stopped campaign.

```bash
python3 -B -m logicpilot.cli bench-campaign --name trackA-fast --designs fast --jobs 16
python3 -B -m logicpilot.cli bench-report --name trackA-fast
```

Adding a method to an existing campaign (`--methods flowtune`) runs only that method; any
other changed setting is refused. `--designs` takes a tier (`fast`, `epfl`, `all`) or a comma list; results go to
`runs/campaigns/<name>/` (`config.json`, `summaries.jsonl`, `ledgers/`, `report.md`).

### Run a Track B transfer campaign

Track B learns one recipe on one EPFL family and applies it unchanged to the other family,
with no evaluations on the test designs. The training score is the mean QoR over the training
designs; each budget checkpoint's best recipe is then mapped and proven on every test design
(an unproven design counts as resyn2, 2.0). Folds: `arith-to-control` (train adder, bar, max,
sin; test the 10 control designs) and `control-to-arith` (train the 8 fast control designs;
test the 9 arithmetic designs, hyp left out).

```bash
python3 -B -m logicpilot.cli bench-transfer --name trackB --methods random,greedy,pilot --jobs 3
python3 -B -m logicpilot.cli bench-report --name trackB
```

## Evaluate a project

Put `logicpilot.json` alongside the RTL. Give it an ID, a top module, a list of up to eight
project-relative Verilog filenames, and, optionally, a testbench and testbench top. A simulation
must exit successfully and print `LOGICPILOT_TESTBENCH_PASS` on its own line. Use the Docker
environment without network access and mount only the project when evaluating RTL outside your
own trusted repository.

```json
{"id":"my-design","top":"my_top","sources":["my_top.v"],
 "testbench":"testbench.v","testbench_top":"tb","depth_limit":8}
```

```sh
python3 -B -m logicpilot.cli baseline --project ./project
python3 -B -m logicpilot.cli evaluate --project ./project balance dc2 dch
python3 -B -m logicpilot.cli simulate --project ./project
```

ABC CEC and an independent Yosys SAT miter must both prove equivalence. The result shows
four-input LUT count and longest LUT depth. These are mapping metrics. Place, route, timing,
switching power and sequential equivalence are outside this starter.

## MCP server

Configure a local stdio MCP client with command `python3`, arguments `-B -m logicpilot.cli mcp`,
and the repository as working directory. Set `LOGICPILOT_PROJECT` before starting to switch from
the built-in example to an explicitly selected project. The tool `harness_list` exposes the
stable tracking ID and version. Runtime tools accept only named operations and use a
12-evaluation session budget; the baseline operation consumes three. EDA commands never run
through a shell.

## GEPA recipe search

GEPA searches on separate training and validation designs and keeps a final comparison against
the short baseline on untouched designs. A proposal requires functional equivalence, eligibility
and no count or depth regression on every held-out design, plus at least one improvement. No
release is activated by the tool. Offline mode replays a fixed list of proposals with real EDA
runs. Live mode accepts an explicitly supplied OpenAI-compatible `CORDIS_BASE_API_URL`,
`CORDIS_BASE_API_KEY` and `CORDIS_BASE_MODEL`, sends the recipe, circuit IDs and summary
metrics, and makes at most five model calls. Keep the key in the terminal environment only.

## Status

See [docs/PLAN.md](docs/PLAN.md), section 2, for what has been verified on this machine, and
section 6 for the roadmap.
