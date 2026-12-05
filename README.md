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

You'll need Yosys (which includes ABC). For the model proposals you also need the Cordis package
with the course environment variables exported in your terminal; the API key is never stored in
this repo. Everything else is plain bash and standard Unix tools, on Linux, WSL or macOS.

```bash
# Linux / WSL
sudo apt install yosys
# macOS
brew install yosys

# check the setup (free, no model calls, about a minute)
./test-synth.sh
```

## Usage

### synth-eval.sh: evaluate one recipe

```bash
./synth-eval.sh <recipe file> [output dir]     # synthesize, check equivalence, measure
./synth-eval.sh --validate <recipe file>       # allowlist check only, no tools run
./synth-eval.sh --check <netlist.blif>         # equivalence check of an existing mapped netlist
```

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

With an output dir, it also saves `mapped.blif`, `recipe.abc`, `abc.log` and `yosys-equiv.log`
there.

### run-experiment.sh: run a whole experiment

```bash
./run-experiment.sh <experiment-name>
```

```bash
# 3 approved recipes, then up to 3 model proposals with the default budget (3 model calls)
./run-experiment.sh exp1

# see the prompt the model would get, without calling it
SYNTH_DRY_RUN=1 ./run-experiment.sh exp1-dry

# rerun the same name to resume; it spends nothing that was already spent
./run-experiment.sh exp1
```

Experiment names may use letters, digits, `.`, `_` and `-`. If any frozen input changed since the
experiment started, a rerun is refused and you have to pick a new name.

### Settings

| Variable | Used by | Default | Meaning |
|---|---|---|---|
| `SYNTH_CONSTRAINTS` | both | `design/constraints.txt` | constraints file to use |
| `SYNTH_TIMEOUT` | synth-eval | `120` | seconds per Yosys or ABC run |
| `SYNTH_APPROVED` | run-experiment | `recipes/approved/` | folder of approved recipes (`*.abc`) |
| `SYNTH_RESULTS` | run-experiment | `results/` | where experiment folders go |
| `SYNTH_DRY_RUN=1` | run-experiment | off | print the proposal prompt, make no model call |
| `SYNTH_AGENT` | run-experiment | `cordis-agent` | command for the model call (tests use a fake) |
| `SYNTH_AGENT_TIMEOUT` | run-experiment | `240` | seconds before a model call is stopped |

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

## Supported inputs

### RTL

| Supported | Not supported |
|---|---|
| Verilog (`.v`) and SystemVerilog (`.sv`, read with `-sv`) | any other extension, binary files |
| combinational logic: `assign`, `always @*`, `always_comb`, operators (`+ - * & \| ^ << >>`, comparisons, signed) | flip-flops and latches: rejected with `SEQUENTIAL_UNSUPPORTED` |
| several modules, parameters, hierarchy (flattened under `top`) | designs Yosys can't parse (the Yosys error is shown) |
| constant outputs (reported with delay `0.00`) | |
| paths with spaces | |

The design used here is `design/alu8.v`, an 8-bit ALU (add, sub, and, or, xor, signed
less-than, shift left, shift right) with a zero flag. To try another design, point `rtl=` and
`top=` at it in a constraints file.

### Constraints file

One `key=value` per line. Spaces around `=`, `#` comments and Windows (CRLF) line endings are
fine. Relative paths are relative to the repo root.

```
top=alu8                 # required: top module name (letters, digits, _)
rtl=design/alu8.v        # required: .v or .sv file
library=lib/tiny.genlib  # required: ABC genlib cell library
max_delay=30             # required: results slower than this are infeasible
budget=6                 # run-experiment only: total evaluations, approved recipes included
```

A missing key is reported by name. `budget` must be at least the number of approved recipes and
at most 50.

### Cell library

`lib/tiny.genlib` is a small teaching library in ABC's genlib format (`GATE name area function;
PIN ...`): INV, BUF, NAND2, NOR2, AND2, OR2, XOR2, XNOR2, AOI21, OAI21, MUX2, plus constant cells.
Delay is in the library's own units. `lib/cells.v` holds a Verilog model of each cell so Yosys can
prove the mapped netlist equivalent to the RTL; a different library needs matching models there.

### Recipes

A recipe file is plain ASCII text: ABC commands separated by `;` or newlines, with optional `#`
comments. Windows line endings and extra spaces are fine.

```
# area: deterministic choice-based rewriting, then area-oriented mapping
dch; map -a
```

The three approved recipes:

| Recipe | Commands | Aims for |
|---|---|---|
| `area.abc` | `dch; map -a` | fewest cells |
| `balanced.abc` | `balance; rewrite; refactor; balance; rewrite -z; refactor -z; balance; map` | the classic resyn2-style middle ground |
| `delay.abc` | `dch; if -g; strash; dch; map` | lowest delay |

Every recipe, approved or proposed, has to pass an allowlist before any tool runs (approved ones
are checked before an experiment spends anything):

| Allowed | Notes |
|---|---|
| `strash`, `balance`, `balance -l` | AIG building and balancing |
| `rewrite`, `refactor` (each with `-z`, `-l`, `-z -l`) | local AIG rewriting |
| `resub`, `resub -z`, `resub -K 4-16`, `resub -K 4-16 -N 1-3`, `resub -z -K 4-16` | resubstitution |
| `dch`, `dch -f`, `dc2`, `dc2 -l` | choice computation and heavier rewriting |
| `fraig`, `ifraig` | functional reduction |
| `if -g`, `if -K 2-6` | SOP balancing or LUT mapping (a `strash` is added after it) |
| `map`, `map -a`, `amap` | standard-cell mapping; must be the last command and appear only there |

Limits: at most 20 commands and 300 characters. Everything else is rejected before ABC starts,
including `system`, `source`, `write_*`, `read_*`, redirects, shell syntax, wrong case and non-ASCII
characters. The script always starts with `strash`.

### Model replies

The harness has to answer a proposal prompt with:

```
RECIPE: <commands separated by ;>
REASON: <one sentence>
```

Markdown around the field names (`**RECIPE:**`, backticks) is tolerated. A reply without a
`RECIPE:` line, a recipe that fails the allowlist, or a repeat of an earlier recipe still uses its
slot and is logged as `INVALID_RECIPE` or `DUPLICATE`.

## Outputs

### synth-eval.sh

Human-readable lines (`recipe:`, `abc:`, `equivalence:`, `cells:`), then one machine-readable last
line:

```
EVAL status=<status> equiv=<PASS|FAIL|-> cells=<n> area=<x> delay=<x> feasible=<yes|no> integrity=<1|0>
```

| Status | Exit | Meaning |
|---|---|---|
| `OK` | 0 | both equivalence checks passed; cells, area and delay measured |
| `VALID` | 0 | `--validate` only: the recipe passes the allowlist |
| `NOT_EQUIVALENT` | 1 | at least one checker proved the netlist differs from the RTL |
| `INVALID_RECIPE` | 2 | the recipe failed the allowlist (the reason is printed) |
| `INPUT_ERROR` / `USAGE` | 2 | missing file, bad constraints, wrong extension, bad arguments |
| `SEQUENTIAL_UNSUPPORTED` | 2 | the design has flip-flops or latches |
| `TOOL_ERROR` | 3 | Yosys or ABC failed (for example a syntax error; the error is shown) |
| `TIMEOUT` | 3 | a tool ran longer than `SYNTH_TIMEOUT` |

`feasible=yes` means `delay <= max_delay`. `integrity=1` means the input files were unchanged
after the run.

### run-experiment.sh

Each experiment gets a folder `results/<name>/`:

| File | Format | Contents |
|---|---|---|
| `frozen.txt` | `sha256  path` per line | hashes of constraints, RTL, library, cell models, approved recipes and `synth-eval.sh` |
| `ledger.tsv` | tab-separated, header row | one row per evaluation: `n source recipe status equiv cells area delay feasible` |
| `pareto.tsv` | same columns, no header | equivalent, feasible, non-dominated rows, sorted by cells |
| `report.md` | Markdown | the ledger and the Pareto front as tables |
| `eval-<n>/` | folder | `report.txt`, `mapped.blif`, `recipe.abc`, `abc.log`, `yosys-equiv.log` |
| `proposal-<n>.txt` / `.abc` | text | the model's reply (key redacted) and the recipe taken from it |
| `agent-<n>.err` | text | the model call's error output, key redacted |

`source` is `approved:<name>` or `model`. Besides the `synth-eval.sh` statuses, ledger rows can
be `DUPLICATE` or `MODEL_ERROR`. The terminal output ends with:

```
EXPERIMENT name=<name> used=<n> budget=<n> calls=<n> pareto=<n>
```

Exit codes: `0` finished, `2` usage or input error (bad name, budget, approved recipe or changed
frozen inputs), `3` a model call failed or the key is missing (results so far are kept; rerun to
resume).

## Safeguards

- **Frozen budget.** The budget and every input are hashed into `frozen.txt` when an experiment
  starts. Every proposal uses one slot, even if it's invalid or a repeat, so model calls can never
  exceed `budget - approved recipes`. There's also a hard cap of 50 evaluations.
- **Two independent equivalence checks.** ABC's `cec` compares the mapped netlist with Yosys's
  generic netlist; Yosys proves a miter between the mapped netlist and the original RTL with SAT.
  A result only counts if both pass.
- **Nothing written next to the inputs.** All tools run on copies in a temp folder, and the inputs
  are hashed before and after each evaluation.
- **Hostile or broken proposals do nothing.** They're rejected by the allowlist and logged.
- **One run per experiment.** A lock (`results/.<name>.lock`, holding the owner's pid) stops two
  runs of the same experiment from racing; a lock left by a crashed run is detected and taken over.
- **Clean interrupts.** Ctrl-C or a kill stops the running model call or Yosys/ABC run too, removes
  the lock, and doesn't count the interrupted slot, so rerunning the name picks up where it left off.
- **Time limits** on every tool run and on the model call.
- **The course key is redacted** from everything printed or saved.

## Tests

```bash
# 82 checks with a fake model: no real model calls, about 1.5 minutes
./test-synth.sh
```

| Group | What's checked |
|---|---|
| approved recipes | all three are equivalent and both checkers agree |
| recipe allowlist | shell commands, command substitution, file writes, `source`, redirects, mapper placement, missing mapper, empty, out-of-range options, 21 commands, spacing, comments, the `strash` after `if` |
| equivalence checking | a mapped netlist passes `--check`; one flipped gate fails both checkers; a truncated netlist is never a pass |
| inputs and constraints | missing files, missing constraints, bad top name, bad timeout, tight delay limit |
| other designs and formats | another design in a folder with spaces, `.sv`, hierarchy and parameters, constant outputs, flip-flops and latches rejected, syntax errors and unknown tops reported, wrong extension, CRLF recipes and constraints, spaces around `=`, missing keys, non-ASCII and binary recipes, `--validate` |
| experiments | budget spent exactly, ledger and call counts, Pareto front correct, resume spends nothing, changed inputs refused, budget limits, bad names, duplicate / hostile / markdown / garbage / failing / slow model replies, key redaction, no key, dry run, budget equal to approved recipes, nothing feasible, an invalid approved recipe stops before spending |
| concurrency and interrupts | a second run of the same experiment is refused and the ledger stays clean; a stale lock is taken over; an experiment interrupted during a model call stops within seconds, leaves no processes or lock behind, doesn't count the interrupted slot, and resumes correctly |
| integrity | `design/`, `lib/`, `recipes/` and `tests/` are untouched by the whole suite |

Fixture designs live in `tests/fixtures/`, and `tests/fake-agent.sh` stands in for the model.

## The Cordis harness

The Cordis harness is the model's instruction file (`SKILL.md`). Cordis installs and signs it
outside the repo (`~/.local/share/cogentive/cordis/`), so the repo keeps copies in
`cordis-harness/`:

| File | What it is |
|---|---|
| `SKILL.md`, `apm.yml` | the installed harness, currently v0.0.6 (byte-identical to the live copy) |
| `target.md` | the skill this project aims for: read the results table, propose one allowed recipe, reply as `RECIPE / REASON` |
| `history/v0.0.1.md` ... `v0.0.6.md` | every version Cordis installed |
| `history/v0.0.7.md` | an automatic version that learned a test answer from the earlier simulation project (rolled back) |
| `history/v0.0.7-recipe-not-installed.md` | what the server built for the recipe-evolution request (proposal `20261205224339-0cb013f1`) |
| `history/v0.0.7-auto-exp1-not-installed.md` | what the server built from an automatic proposal after exp1 (proposal `20261205230021-7da819b8`) |
| `history/target-simulation.md` | the target for the earlier simulation version |

Both recipe-aware versions were built correctly by the server, but neither ever ran. After the
rollback to v0.0.6, the server numbers every new version 0.0.7 again, and the local installer
reuses the stale 0.0.7 folder from the rolled-back version instead of unpacking the new bundle. So
each accepted proposal silently reactivated the old simulation skill, and each time the harness was
rolled back to v0.0.6. Because the experiment prompt spells out the `RECIPE / REASON` format,
v0.0.6 follows it anyway (all three exp1 proposals were valid).

After any real run, check `cordis-evolution status`. If it shows 0.0.7, compare
`releases/0.0.7/skills/main/SKILL.md` with `cordis-harness/history/v0.0.7.md`; if they match, the
stale version is active again and `cordis-evolution rollback` restores v0.0.6.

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
