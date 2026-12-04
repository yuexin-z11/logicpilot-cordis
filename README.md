# LogicPilot

Course project (slot C12, chips and computer architecture): a Cordis harness that simulates a
Verilog module with its testbench and explains the most likely bug when tests fail.

## How it works

LogicPilot does not run before the simulation and is not a faster simulator: it runs the normal
simulation itself, then reads the output so you don't have to.

```
your .v + testbench
        |
        v
logicpilot.sh --> iverilog + vvp (the normal simulation, in a temp folder)
        |
        v
reads the output itself: PASS / FAIL / hang / crash / compile error
        |
        +-- PASS --> done, no model call
        |
        +-- FAIL --> picks failing tests, works out the exact facts,
                     sends them with your module to the model once
                         |
                         v
                   likely bad line + fix + explanation,
                   then checked against the real file
```

| | Running `iverilog` + `vvp` yourself | LogicPilot |
|---|---|---|
| Speed | same simulation | same, plus a few seconds for the model call (only on FAIL) |
| Output | hundreds of raw lines (the adder prints 512) | a short report: up to 20 sample failures, their pattern, one line to look at |
| Finding the bug | you work out why the outputs are wrong | it points at the line (3 of 3 correct in round 5) and gives a fix |
| Hang / `$fatal` / odd output | terminal hangs or prints confusing text | reported as `TIMEOUT` / `CRASH` / `UNKNOWN_FORMAT` |
| Scripting | you parse the output yourself | one machine-readable `LOGICPILOT` line and exit codes |

## Layout

- `logicpilot.sh`: runs `iverilog` + `vvp` in a temp directory, checks that the inputs are unchanged
  (sha256 before/after), prints PASS/FAIL with the failing `TEST` lines, and on FAIL makes one
  `cordis-agent` call to explain the bug from the real simulator output.
- `run-round.sh`: runs a set of designs (`new`, `repeat` or `pass`), saves each report under
  `results/<round>/` and grades the model's `LINE:` against `logicpilot-tests/answers.txt`.
- `logicpilot-tests/`: three designs, each with a correct version, two broken versions and a
  self-checking testbench; `answers.txt` is the grading key (never sent to the model).
- `results/`: saved reports from the test rounds.

| Design | Broken file | Injected bug |
|---|---|---|
| 4-bit ripple-carry adder | `adder4_bug.v` | carry-in ignored in the first stage |
| 8-bit 2:1 mux | `mux2_bug.v` | select inverted |
| 4-bit counter | `counter4_bug.v` | counts even when `en = 0` |
| 4-bit ripple-carry adder | `adder4_bug2.v` | carry-out taken from the wrong stage |
| 8-bit 2:1 mux | `mux2_bug2.v` | bit 0 always comes from `a` |
| 4-bit counter | `counter4_bug2.v` | enable has priority over reset |

The prompt sent to the harness contains only real simulator output: a mixed sample of failing
`TEST` lines (first 5, 10 spread through the middle, last 5), each with computed facts
(`actual-expected`, differing bits), and the module source with comments stripped and original
line numbers kept. The harness replies as `VERDICT / LINE / FIX / EXPLANATION`.

Testbench output format: `TEST <n> PASS`, `TEST <n> FAIL expected=<v> actual=<v> inputs=<...>`,
then `SUMMARY PASS` or `SUMMARY FAIL <k> of <n> failed`.

## Usage

Requires Icarus Verilog and the Cordis package, with the course environment variables exported in
the current terminal (the key is never stored in this repo).

```bash
./logicpilot.sh logicpilot-tests/adder4_bug.v logicpilot-tests/tb_adder4.v
# preview the prompt without a model call
LOGICPILOT_DRY_RUN=1 ./logicpilot.sh logicpilot-tests/mux2_bug.v logicpilot-tests/tb_mux2.v
```

Correct designs report PASS without any model call; broken designs use one DeepSeek call, and an
identical prompt is answered from a local cache (`~/.cache/logicpilot`) at no cost.

### Example

Input: a mux whose select branch corrupts bit 0 (`logicpilot-tests/mux2_bug2.v`, line 10) and its
testbench.

```bash
./logicpilot.sh logicpilot-tests/mux2_bug2.v logicpilot-tests/tb_mux2.v
```

Output (round 5, paths shortened):

```
=== LogicPilot: mux2_bug2.v + tb_mux2.v ===
inputs: UNCHANGED (input sha256 and folder listing identical before and after)
simulator: SUMMARY FAIL 3 of 10 failed
result: FAIL (3 failing tests; 3 sampled below)
  TEST 1 FAIL expected=0xff actual=0xfe inputs=a=0x00,b=0xff,sel=1
  TEST 3 FAIL expected=0x00 actual=0x01 inputs=a=0xff,b=0x00,sel=1
  TEST 5 FAIL expected=0x5a actual=0x5b inputs=a=0xa5,b=0x5a,sel=1

=== Harness explanation ===
VERDICT: FAIL
LINE: 10
FIX:     assign y = sel ? b : a;
EXPLANATION: ... instead of passing b through unchanged when sel=1, it builds a value from the
top 7 bits of b concatenated with bit 0 of a ...

=== Checks ===
verdict: FAIL (from the simulator)
cited line 10: assign y = sel ? {b[7:1], a[0]} : a;
model call: called
LOGICPILOT result=FAIL kind=TEST_FAIL model=called line=10 line_check=ok verdict_check=ok format_ok=1 integrity=1
```

A correct design (`mux2.v`) prints `result: PASS` and `LOGICPILOT result=PASS kind=PASS
model=skipped`, with no model call. `result=FAIL` means the design is broken, not the harness.

### Use cases

- Debugging a homework or lab module: get the failing cases and a pointer to the likely line
  instead of reading 512 lines of testbench output (for example, "line 24: `cout` uses `c[3]`
  instead of `c[4]`; every failure is off by exactly 16").
- Checking a fix: rerun after editing; a PASS costs no model call.
- Batch grading or regression: `run-round.sh` runs a set of designs, grades the cited line
  against an answer key and counts model calls; the machine-readable `LOGICPILOT` line and exit
  codes make it easy to script.
- Spotting testbench problems: hangs, missing `$finish`, crashes and unknown output formats are
  reported as such rather than blamed on the module.

### Robustness

The script, not the model, decides the verdict whenever the simulator output allows it:

| Kind | When |
|---|---|
| `PASS` | `SUMMARY PASS`, no `FAIL` lines, clean exit |
| `TEST_FAIL` | any `TEST n FAIL` line (even if the testbench also claims `SUMMARY PASS`) |
| `COMPILE_ERROR` | iverilog failed |
| `TIMEOUT` | vvp ran longer than `LOGICPILOT_SIM_TIMEOUT` (default 20 s), e.g. no `$finish` |
| `OUTPUT_LIMIT` | more than 2 MB of output (print inside an endless loop) |
| `CRASH` | vvp exited abnormally, e.g. `$fatal` |
| `NO_SUMMARY` | some tests passed, then the testbench stopped without `SUMMARY` |
| `UNKNOWN_FORMAT` | no `TEST`/`SUMMARY` lines; the model judges the raw output |

Other safeguards: compile and simulation run inside a temp directory (waveform dumps never land
next to the inputs), input hashes and folder listings are compared before and after, x/z values
get a note instead of false arithmetic, swapped arguments are detected, `.sv` files compile with
`-g2012`, `$readmemh` data files are copied in, prompts are always kept under the 8000-char limit,
the model's `VERDICT` is overruled by the simulator and its `LINE` is checked against the file,
transient gateway errors get exactly one retry, and the course key is redacted from any error.

Exit codes: `0` PASS, `1` design FAIL, `2` usage or input error, `3` model call failed (the
simulator result is still printed). The last line is machine-readable, e.g.
`LOGICPILOT result=FAIL kind=TEST_FAIL model=called line=24 line_check=ok ...`.

### Tests

```bash
# 58 edge-case checks with a fake model: zero real model calls, about 20 s
./test-edge.sh
```

This checks the harness itself, not a design: run it after changing `logicpilot.sh` to confirm
every edge case is still handled. Fixtures live in `logicpilot-tests/edge/` (hanging, runaway, undriven, free-form, crashing and
malformed cases, plus `fake-agent.sh`).

```bash
# run and grade the unseen bug variants (3 model calls)
./run-round.sh round5-new new
```

## Results

| Round | Set | Script | Faulty line found | Notes |
|---|---|---|---|---|
| 1 | original bugs | first version | 3 of 3 | correct diagnoses |
| 2 | unseen bugs | first version | 3 of 3 | adder explanation described the +16/-16 pattern backwards |
| 3 | original bugs (repeat) | first version | 3 of 3 | consistent with round 1 |
| 4 | unseen bugs | computed facts + mixed sample + line numbers | 3 of 3 (auto-graded) | adder pattern explained correctly in both directions |
| 5 | unseen bugs | hardened script (kinds, checks, cache) | 3 of 3 (auto-graded) | verdict and cited line verified for all 3; 3 model calls |

## Findings

- Cordis evolution is instruction-only. Every evolution (v0.0.1-v0.0.4) changed only
  `skills/main/SKILL.md`, including a proposal that explicitly asked to change
  `bin/cordis-agent.mjs`; the server reported `changed_files: ['skills/main/SKILL.md']` and called
  the result an "instruction-only harness".
- The runner makes a single chat call with no tool execution, so on its own the harness invented
  simulator output that looked real. `logicpilot.sh` runs the tools and sends only real output.
- Giving the model exact computed facts fixed its arithmetic error on the adder pattern.
- Every `cordis-agent` run also submits an automatic evolution proposal (one GLM job per run).
  Proposals that carried long prompts failed with "GLM did not return a bootstrap JSON object";
  short proposals succeeded.
