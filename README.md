# LogicPilot

LogicPilot is a course project for slot C12 (chips and computer architecture, Builder track). It
automates a bounded logic-synthesis experiment: it takes one small design, compares three approved
synthesis recipes, lets a Cordis harness propose new recipes within a fixed evaluation budget, and
reports which results are equivalent to the RTL and how they trade cell count against delay.

| C12 brief | How LogicPilot does it |
|---|---|
| Automate a bounded synthesis experiment | `run-experiment.sh` runs the whole experiment from one command and stops when the budget is spent |
| Compare three recipes on one small design | three approved ABC recipes (`recipes/approved/`) on an 8-bit ALU (`design/alu8.v`) |
| Equivalent behavior plus measured cell count and delay | every netlist is proven equivalent twice (ABC `cec` and a Yosys SAT miter against the RTL), then cells, area and delay are measured |
| Multi-objective search with a frozen evaluation budget | the budget and all inputs are hashed when an experiment starts; model proposals fill the remaining slots; the result is the Pareto front of cells vs delay |
| Persona: EDA research student | the scripts do what a research student would do by hand, and keep a ledger of every run |
| Tools: logic synthesis and equivalence checker | Yosys + ABC for synthesis, ABC `cec` + Yosys `sat` for equivalence |
| Inputs: RTL, constraints, approved recipes | `design/alu8.v`, `design/constraints.txt`, `recipes/approved/*.abc` |
| Evolves: synthesis recipe | the Cordis harness proposes the next recipe from the results table (`cordis-harness/`) |

## How it works

```
design/alu8.v + constraints.txt + recipes/approved/*.abc
        |
        v
run-experiment.sh  -- freezes inputs and budget (frozen.txt)
        |
        +-- for each approved recipe, then each model proposal:
        |       synth-eval.sh
        |         1. check the recipe against the ABC command allowlist
        |         2. Yosys: RTL -> generic gates
        |         3. ABC: run the recipe, map to lib/tiny.genlib
        |         4. equivalence: ABC cec + Yosys SAT miter vs the RTL
        |         5. measure cells, area, delay; check the delay limit
        |       -> one row in ledger.tsv
        |
        +-- while budget is left: send the ledger to the Cordis harness,
        |   get back "RECIPE: ..." (one model call), evaluate it
        |
        v
pareto.tsv + report.md  (equivalent, feasible, non-dominated results)
```

The model never runs anything. It only reads the results table and suggests the next recipe. The
scripts check that suggestion, run the tools, verify equivalence and measure the result, so a bad
or invented suggestion can't produce a wrong answer; at worst it wastes one slot of the budget.

## Getting started

You'll need Yosys (which includes ABC), and for the model proposals, the Cordis package with the
course environment variables exported in your terminal. The API key is never stored in this repo.

```bash
# Linux / WSL
sudo apt install yosys
# macOS
brew install yosys
```

Evaluate one recipe:

```bash
./synth-eval.sh recipes/approved/area.abc
```

```
=== synth-eval: alu8 ===
recipe: dch; map -a
abc:    strash; dch; map -a
equivalence: abc_cec=PASS yosys_sat=PASS
cells: 275   area: 462.50   delay: 29.40 (max 30, feasible: yes)
EVAL status=OK equiv=PASS cells=275 area=462.50 delay=29.40 feasible=yes integrity=1
```

Run a whole experiment (3 approved recipes plus up to 3 model proposals with the default budget):

```bash
./run-experiment.sh exp1

# see the prompt the model would get, without calling it
SYNTH_DRY_RUN=1 ./run-experiment.sh exp1-dry
```

Each experiment gets its own folder under `results/<name>/` with `frozen.txt` (input hashes),
`ledger.tsv` (every evaluation), `pareto.tsv`, `report.md`, and one `eval-<n>/` folder per recipe
holding the mapped netlist and tool logs. Rerunning the same name resumes it without spending more
budget; if any frozen input changed, it refuses and asks for a new name.

### Example run

This run used the fake model from the tests, so the proposals are canned, but every number was
measured by the real tools:

```
started experiment t1 (budget 6, frozen in frozen.txt)
approved recipes:
  #1  approved:area      OK             cells=275  delay=29.40  dch; map -a
  #2  approved:balanced  OK             cells=304  delay=22.60  balance; rewrite; refactor; balance; rewrite -z; refactor -z; balance; map
  #3  approved:delay     OK             cells=314  delay=19.60  dch; if -g; strash; dch; map
asking the model for recipe #4 (budget left: 3)
  #4  model              OK             cells=276  delay=23.00  dc2; dch; map
asking the model for recipe #5 (budget left: 2)
  #5  model              OK             cells=270  delay=29.20  dch -f; map -a
asking the model for recipe #6 (budget left: 1)
  #6  model              OK             cells=305  delay=20.60  rewrite; resub -K 8; dch; map

pareto front (cells vs delay):
  #5  model              cells=270  delay=29.20  dch -f; map -a
  #4  model              cells=276  delay=23.00  dc2; dch; map
  #2  approved:balanced  cells=304  delay=22.60  balance; rewrite; refactor; balance; rewrite -z; refactor -z; balance; map
  #6  model              cells=305  delay=20.60  rewrite; resub -K 8; dch; map
  #3  approved:delay     cells=314  delay=19.60  dch; if -g; strash; dch; map
evaluations used: 6 of 6; model calls this run: 3
EXPERIMENT name=t1 used=6 budget=6 calls=3 pareto=5
```

Recipe #5 beat the approved area recipe on both objectives (270 cells at delay 29.2 vs 275 at
29.4), so the approved one drops off the front.

## Inputs

### Design and constraints

`design/alu8.v` is an 8-bit ALU (add, sub, and, or, xor, signed less-than, shift left, shift
right) with a zero flag. `design/constraints.txt` sets the rest:

```
top=alu8
rtl=design/alu8.v
library=lib/tiny.genlib
budget=6          # total evaluations per experiment, approved recipes included
max_delay=30      # results slower than this are infeasible
```

`lib/tiny.genlib` is a small teaching cell library (INV, BUF, NAND2, NOR2, AND2, OR2, XOR2,
XNOR2, AOI21, OAI21, MUX2) with an area per cell and a delay per pin, in ABC's genlib format.
Delay is in the library's own units. `lib/cells.v` has a Verilog model of each cell so Yosys can
check the mapped netlist against the RTL.

### Recipes

A recipe is a list of ABC commands separated by `;` (comments with `#` are fine). The three
approved ones:

| Recipe | Commands | Aims for |
|---|---|---|
| `area.abc` | `dch; map -a` | fewest cells |
| `balanced.abc` | `balance; rewrite; refactor; balance; rewrite -z; refactor -z; balance; map` | the classic resyn2-style middle ground |
| `delay.abc` | `dch; if -g; strash; dch; map` | lowest delay |

Every recipe, approved or proposed, has to pass an allowlist before it runs:

- Allowed: `strash`, `balance`, `rewrite`, `refactor`, `resub` (with `-z`, `-l`, `-K 4-16`,
  `-N 1-3` where they apply), `dch`, `dch -f`, `dc2`, `fraig`, `ifraig`, `if -g`, `if -K 2-6`.
- The last command must be a mapper: `map`, `map -a` or `amap`, and only there.
- At most 20 commands and 300 characters.
- Anything else is rejected before ABC starts, including `system`, `source`, `write_*`,
  redirects and shell syntax.

The script always starts with `strash` and adds one after any `if`, so recipes don't have to
worry about network types.

## Safeguards

- **Frozen budget.** The budget, the RTL, the constraints, the library, the cell models, the
  approved recipes and `synth-eval.sh` itself are hashed into `frozen.txt` when an experiment
  starts. Every proposal uses one slot, even if it's invalid or a repeat, so the number of model
  calls can never exceed `budget - approved recipes`. There's also a hard cap of 50.
- **Two independent equivalence checks.** ABC's `cec` compares the mapped netlist with Yosys's
  generic netlist; Yosys proves a miter between the mapped netlist and the original RTL with SAT.
  A result only counts if both pass.
- **Nothing written next to the inputs.** All tools run in a temp folder, and the inputs are
  hashed before and after each evaluation.
- **Hostile or broken proposals do nothing.** They're rejected by the allowlist and logged.
- **Time limits** on every tool run (`SYNTH_TIMEOUT`, default 120 s) and on the model call
  (`SYNTH_AGENT_TIMEOUT`, default 240 s).
- **The course key is redacted** from anything printed or saved.

Exit codes for `synth-eval.sh`: `0` equivalent, `1` not equivalent, `2` invalid recipe or input,
`3` tool error or timeout. Its last line is machine-readable (`EVAL status=... cells=...`), and
`run-experiment.sh` ends with `EXPERIMENT name=... used=... budget=... calls=... pareto=...`.

## Tests

```bash
# 51 checks with a fake model: no real model calls, about 40 s
./test-synth.sh
```

They cover the approved recipes, the allowlist (shell commands, file writes, includes, mapper
placement, length, option ranges), equivalence checking (a netlist with one flipped gate must fail
both checkers), bad inputs, budget accounting, resume, frozen-input changes, duplicate, hostile,
markdown, garbage, failing and slow model replies, key redaction, and that `design/`, `lib/` and
`recipes/` are never modified.

## The Cordis harness

`cordis-harness/target.md` is the skill this project needs: read the results table, propose one
new recipe from the allowed commands, and reply as `RECIPE / REASON`. The installed harness was
built for the earlier simulate-and-explain version of this project (its history is in
`cordis-harness/history/`). An evolution request for the recipe job was built correctly by the
Cordis server (`history/v0.0.7-recipe-not-installed.md`), but it reused the version number of an
earlier rolled-back v0.0.7, and the local installer activated that stale folder instead of the new
bundle (proposal `20261205224339-0cb013f1`). The harness was rolled back to v0.0.6. Because the
experiment prompt spells out the `RECIPE / REASON` format, v0.0.6 followed it anyway; replies
without a `RECIPE:` line would simply use up their slot.

## Results

Approved recipes on `alu8` (measured, both equivalence checks passed):

| Recipe | Cells | Area | Delay | On the Pareto front |
|---|---|---|---|---|
| area | 275 | 462.5 | 29.4 | yes |
| balanced | 304 | 519.0 | 22.6 | yes |
| delay | 314 | 529.0 | 19.6 | yes |

The three approved recipes already form a clean trade-off: going from the area recipe to the delay
recipe costs 39 more cells (+14%) for a third less delay.

### Experiment exp1 (real model, budget 6)

The first real run used harness v0.0.6 with 3 model calls. All three proposals had a valid
`RECIPE:` line, passed the allowlist and both equivalence checks, and all three landed on the
Pareto front (full report: `results/exp1/report.md`):

| # | Source | Recipe | Cells | Area | Delay | Pareto |
|---|---|---|---|---|---|---|
| 1 | approved:area | `dch; map -a` | 275 | 462.5 | 29.4 | no (beaten by #4) |
| 2 | approved:balanced | `balance; rewrite; refactor; balance; rewrite -z; refactor -z; balance; map` | 304 | 519.0 | 22.6 | yes |
| 3 | approved:delay | `dch; if -g; strash; dch; map` | 314 | 529.0 | 19.6 | yes |
| 4 | model | `dch; if -g; strash; dch; dc2; map -a` | 270 | 456.0 | 28.6 | yes |
| 5 | model | `dch; if -g; strash; dch; dc2; balance; map -a` | 280 | 465.0 | 26.0 | yes |
| 6 | model | `dch; if -g; strash; dch; dc2; refactor -z; balance; map -a` | 288 | 469.0 | 25.8 | yes |

- Recipe #4 beat the approved area recipe on both objectives (270 vs 275 cells, 28.6 vs 29.4
  delay), so the front now has five points instead of three.
- The model built on what the table showed: it combined the delay recipe's `dch; if -g` start
  with area-oriented `dc2` and `map -a`, then tried small variations.
- Its stated reasons weren't always right: #5 and #6 were meant to "trim cells" but actually
  added cells while lowering delay. The measured numbers, not the reasons, decide the front.

## Background

The first version of LogicPilot simulated a module with a testbench and asked the harness to
explain failing tests. That work, its test rounds and its findings about Cordis (evolution only
changes `SKILL.md`, long proposals fail, automatic proposals can learn test answers) are on the
`main` branch.
