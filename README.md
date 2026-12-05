# LogicPilot

LogicPilot is a course project for slot C12 (chips and computer architecture). You give it a
Verilog module and its testbench. It runs the simulation, tells you whether the design passed, and
if it didn't, it points at the line that's probably wrong and explains why in plain English.

It's built on Cordis: the explanation comes from one call to the course model, and everything else
(running the simulator, reading the results, checking the answer) is done by a local script.

## Why not just run the simulator?

You can, and LogicPilot doesn't replace it. It runs the same `iverilog` + `vvp` simulation you
would, so it isn't faster. What it saves you is the next part: reading the output and figuring
out what went wrong.

Here's what happens when you run it:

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

And here's how that compares to doing it by hand:

| | Running `iverilog` + `vvp` yourself | LogicPilot |
|---|---|---|
| Speed | same simulation | same, plus a few seconds for the model call (only on FAIL) |
| Output | hundreds of raw lines (the adder prints 512) | a short report: up to 20 sample failures, their pattern, one line to look at |
| Finding the bug | you work out why the outputs are wrong | it points at the line (3 of 3 correct in round 5) and suggests a fix |
| Hang / `$fatal` / odd output | the terminal hangs or prints something confusing | reported as `TIMEOUT` / `CRASH` / `UNKNOWN_FORMAT` |
| Scripting | you parse the output yourself | one machine-readable `LOGICPILOT` line and exit codes |

## When it's useful

- **Debugging a lab.** Say your adder fails 128 of 512 tests. Instead of scrolling through all of
  them, you get something like "line 24: `cout` uses `c[3]` instead of `c[4]`; every failure is off
  by exactly 16."
- **Checking a fix.** Edit, rerun. If it passes, that's instant and doesn't call the model at all.
- **Grading or regression testing.** `run-round.sh` runs a batch of designs, checks the cited line
  against an answer key and counts how many model calls it used. The last line of every report
  and the exit code are easy to read from another script.
- **Catching testbench mistakes.** If the testbench hangs, crashes or forgets `$finish`, LogicPilot
  says so instead of blaming your module.

## Getting started

You'll need Icarus Verilog, the Cordis package, and the course environment variables exported in
your terminal. The API key is never stored in this repo; it only lives in your shell.

It runs on Linux (including WSL) and should run on macOS (checked by hiding the Linux-only tools,
not yet on a real Mac). On a Mac, install Icarus Verilog with
`brew install icarus-verilog`; `brew install coreutils` is optional (without it, the scripts use
`shasum` and `perl` for checksums and time limits, which macOS already has).

```bash
./logicpilot.sh logicpilot-tests/adder4_bug.v logicpilot-tests/tb_adder4.v

# see the prompt that would be sent, without calling the model
LOGICPILOT_DRY_RUN=1 ./logicpilot.sh logicpilot-tests/mux2_bug.v logicpilot-tests/tb_mux2.v
```

A design that passes never calls the model. A failing one uses a single DeepSeek call, and if you
run the exact same case again, the answer comes from a local cache (`~/.cache/logicpilot`) for free.

### Input format

```bash
./logicpilot.sh <module.v> <testbench.v>
```

Two files, module first, testbench second (if they're swapped, LogicPilot notices and fixes it):

- **Module:** a Verilog file (`.v`) with the design under test. SystemVerilog (`.sv`) works too.
  Each file must be plain text, contain a `module`, and be under 200 KB.
- **Testbench:** a Verilog file that instantiates the module, drives inputs, checks outputs and
  ends with `$finish`. Data files it loads with `$readmemh` (`.hex`, `.mem`, `.dat`) can sit in the
  same folder.

To get the most out of it, the testbench should print one line per test and a summary at the end:

```
TEST <n> PASS
TEST <n> FAIL expected=<value> actual=<value> inputs=<name>=<value>,...
SUMMARY PASS
SUMMARY FAIL <k> of <n> failed
```

Values can be decimal or hex (`0x..`). A minimal checking block looks like this:

```verilog
if (y === expected)
    $display("TEST %0d PASS", n);
else begin
    fails = fails + 1;
    $display("TEST %0d FAIL expected=0x%02h actual=0x%02h inputs=a=0x%02h,b=0x%02h,sel=%0d",
             n, expected, y, a, b, sel);
end
...
if (fails == 0) $display("SUMMARY PASS");
else            $display("SUMMARY FAIL %0d of %0d failed", fails, n);
$finish(0);
```

See `logicpilot-tests/tb_mux2.v` for a complete example. A testbench that prints something else
still works: it's reported as `UNKNOWN_FORMAT` and the model judges the raw output, but the
pass/fail verdict is less reliable and you don't get the computed facts.

### What the output looks like

This is a real run from round 5. The module is a mux whose `sel = 1` branch messes up bit 0
(`logicpilot-tests/mux2_bug2.v`, line 10):

```bash
./logicpilot.sh logicpilot-tests/mux2_bug2.v logicpilot-tests/tb_mux2.v
```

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

A common point of confusion: `result=FAIL` means the *design* is broken, not LogicPilot.
Run it on the correct `mux2.v` and you get `result: PASS` and
`LOGICPILOT result=PASS kind=PASS model=skipped`, with no model call.

## What's in the repo

- `logicpilot.sh` is the main script. It compiles and simulates in a temp folder, makes sure your
  files weren't touched (sha256 before and after), prints PASS or FAIL with the failing tests, and
  on a FAIL asks the model to explain the bug from the real simulator output.
- `run-round.sh` runs a whole set of designs (`new`, `repeat` or `pass`), saves each report under
  `results/<round>/` and grades the model's `LINE:` against `logicpilot-tests/answers.txt`.
- `logicpilot-tests/` holds three small designs. Each has a correct version, two broken versions
  and a self-checking testbench. `answers.txt` is the grading key and is never shown to the model.
- `results/` has the saved reports from every test round.
- `cordis-harness/` holds the Cordis harness instructions. `SKILL.md` and `apm.yml` match the
  installed harness (v0.0.6). `history/v0.0.1.md` to `history/v0.0.7.md` are every version Cordis
  evolution produced: up to v0.0.4 the skill described running the tools, which the runner can't
  do; v0.0.5 and v0.0.6 came from two short evolution requests and describe the real job (judge
  only the supplied simulator output, never contradict the script's verdict, use LINE 0 when the
  module is not at fault, reply as `VERDICT / LINE / FIX / EXPLANATION`). `target.md` is the
  hand-written target those requests aimed for. The live, signed harness is under
  `~/.local/share/cogentive/cordis/`; the Cordis runtime code (`bin/`, `lib/`) belongs to
  Cogentive and isn't copied here.

The planted bugs:

| Design | Broken file | Bug |
|---|---|---|
| 4-bit ripple-carry adder | `adder4_bug.v` | carry-in is ignored in the first stage |
| 8-bit 2:1 mux | `mux2_bug.v` | select is inverted |
| 4-bit counter | `counter4_bug.v` | counts even when `en = 0` |
| 4-bit ripple-carry adder | `adder4_bug2.v` | carry-out comes from the wrong stage |
| 8-bit 2:1 mux | `mux2_bug2.v` | bit 0 always comes from `a` |
| 4-bit counter | `counter4_bug2.v` | enable wins over reset |

The testbenches all print the same simple format: `TEST <n> PASS` or
`TEST <n> FAIL expected=<v> actual=<v> inputs=<...>`, then `SUMMARY PASS` or
`SUMMARY FAIL <k> of <n> failed`.

### What the model actually sees

Only real simulator output, never anything made up:

- a sample of failing tests (the first 5, 10 spread across the middle, and the last 5)
- for each one, the exact difference (`actual - expected`) and which bits differ, worked out by
  the script so the model doesn't have to do arithmetic
- the module source with comments removed (so hints like `// bug here` can't leak) and the
  original line numbers kept

It answers in four parts: `VERDICT / LINE / FIX / EXPLANATION`.

## Handling the weird cases

LogicPilot is meant to hold up when things go wrong, not just on the happy path. Wherever the
simulator output is clear, the script decides the result itself and doesn't trust the model:

| Kind | What happened |
|---|---|
| `PASS` | `SUMMARY PASS`, no `FAIL` lines, clean exit |
| `TEST_FAIL` | at least one `TEST n FAIL` line (even if the testbench also claims `SUMMARY PASS`) |
| `COMPILE_ERROR` | iverilog couldn't compile it |
| `TIMEOUT` | ran longer than `LOGICPILOT_SIM_TIMEOUT` (20 s by default), e.g. no `$finish` |
| `OUTPUT_LIMIT` | printed more than 2 MB (usually a print inside an endless loop) |
| `CRASH` | vvp died, e.g. on `$fatal` |
| `NO_SUMMARY` | some tests ran, then the testbench stopped without a `SUMMARY` |
| `UNKNOWN_FORMAT` | no `TEST`/`SUMMARY` lines at all, so the model judges the raw output |

A few other things it takes care of:

- Waveform dumps and other files land in a temp folder, never next to your sources.
- Undriven `x`/`z` values get a note instead of nonsense arithmetic.
- If you pass the testbench first by mistake, it notices and swaps them.
- `.sv` files compile with `-g2012`, and `$readmemh` data files get copied in.
- Prompts always stay under the 8000-character limit.
- If the model's verdict disagrees with the simulator, the simulator wins. The line it cites is
  checked against the actual file.
- A temporary gateway error gets exactly one retry, never a loop.
- The course key is blanked out of any error message.

Exit codes: `0` pass, `1` the design failed, `2` bad usage or input, `3` the model call failed (you
still get the simulator result).

### Testing the harness itself

```bash
# 58 edge-case checks using a fake model: no real model calls, about 20 s
./test-edge.sh
```

This tests LogicPilot, not a design. Run it after any change to `logicpilot.sh` to make sure
nothing broke. The tricky inputs it uses (hanging, runaway, undriven, free-form, crashing and
malformed testbenches, plus `fake-agent.sh`) are in `logicpilot-tests/edge/`.

To grade the model on the unseen bugs (3 model calls; each round needs a new name):

```bash
./run-round.sh round7-new new
```

## Results

| Round | Set | Script version | Faulty line found | Notes |
|---|---|---|---|---|
| 1 | original bugs | first version | 3 of 3 | correct diagnoses |
| 2 | unseen bugs | first version | 3 of 3 | adder explanation got the +16/-16 pattern backwards |
| 3 | original bugs (repeat) | first version | 3 of 3 | same answers as round 1 |
| 4 | unseen bugs | computed facts + mixed sample + line numbers | 3 of 3 (auto-graded) | adder pattern explained correctly both ways |
| 5 | unseen bugs | hardened script (kinds, checks, cache) | 3 of 3 (auto-graded) | verdict and cited line verified for all 3; 3 model calls |
| 6 | unseen bugs | harness v0.0.6 (explain-only skill) | 3 of 3 (auto-graded) | same answers with the evolved skill; adder note misread "differing bits: 4" as a count, so the label now says bit positions |

## Harness versions

Every version Cordis produced is kept in `cordis-harness/history/`, so the changes can be compared
with `diff cordis-harness/history/v0.0.4.md cordis-harness/history/v0.0.5.md`.

| Version | File | What changed |
|---|---|---|
| v0.0.1 | `history/v0.0.1.md` | first harness: checksum the inputs, compile with iverilog, run vvp, report PASS or FAIL (6 steps) |
| v0.0.2 | `history/v0.0.2.md` | checks both files exist first; stops with FAIL if compilation fails (8 steps) |
| v0.0.3 | `history/v0.0.3.md` | temp directory, sha256, one model call for a failing-test list and a plain-English explanation; never invent output |
| v0.0.4 | `history/v0.0.4.md` | runs iverilog and vvp "via execFile, with no shell"; still assumes the model can run tools, which it can't |
| v0.0.5 | `history/v0.0.5.md` | turned explain-only: never run tools, judge only the supplied output, reply as VERDICT / LINE / FIX / EXPLANATION |
| v0.0.6 | `history/v0.0.6.md` (installed, = `SKILL.md`) | never contradict a given verdict, decide only when none is given, LINE 0 when the module isn't at fault |
| v0.0.7 | `history/v0.0.7.md` (rolled back) | automatic proposal from a round 6 run: trust computed facts, match the shared delta and differing bit to one line; its example ("a carry-out tap reading the wrong carry index") describes the adder test bug, so it was rolled back to keep the tests blind |
| target | `target.md` | hand-written goal that the v0.0.5 and v0.0.6 requests aimed for |

v0.0.1 came from the first prompt, which defines the harness; v0.0.2 to v0.0.4 came from evolution
proposals during testing; v0.0.5 and v0.0.6 came from two short, targeted evolution requests; v0.0.7
came from the automatic proposal of a round 6 run (the other two round 6 proposals failed).

## Benchmark

Measured on WSL (Linux on Windows) with the repo on the `D:` drive, median of 5 runs, using
local and cached runs only (no real model calls).

### Speed

| Design | Plain iverilog + vvp | LogicPilot, no model (PASS or dry run) | LogicPilot, cached answer | Real model call |
|---|---|---|---|---|
| adder4 (correct) | 15 ms | 125 ms | not needed | not needed |
| adder4_bug2 | 16 ms | 168 ms | 180 ms | ~2-3 s* |
| mux2_bug2 | 13 ms | 196 ms | 224 ms | ~3 s* |
| counter4_bug2 | 13 ms | 194 ms | 186 ms | ~2 s* |

\*Estimated from the times round 6 saved each report, not a measured timer.

- The designs themselves simulate almost instantly (about 10 ms to compile, 7 ms to run).
- LogicPilot adds about 0.1-0.2 s for input checks, the temp folder and building the prompt; part
  of that is WSL being slow to read files on a Windows drive.
- The model call is the only slow step, and it only happens on a FAIL. A passing design never
  pays for it, and a repeated run comes back from the cache in about 0.2 s.

### Output size

| Design | Plain simulator output | Prompt sent to the model | LogicPilot report |
|---|---|---|---|
| adder4_bug2 | 513 lines (128 failures) | 3,670 chars (20 sampled failures) | 38 lines |
| mux2_bug2 | 11 lines (3 failures) | 1,299 chars | 21 lines |
| counter4_bug2 | 22 lines (1 failure) | 1,174 chars | 19 lines |

Every prompt stays well under the 8,000-character limit.

### Accuracy and reliability

| Rounds | Version | Faulty line found |
|---|---|---|
| 1-3 | first script, original and unseen bugs | 9 of 9 |
| 4 | computed facts + line numbers | 3 of 3 |
| 5 | hardened script | 3 of 3 |
| 6 | evolved harness v0.0.6 | 3 of 3 |
| **Total** | | **18 of 18** (18 real calls) |

The edge-case suite passes 58 of 58, including 6 runs in parallel, with zero real calls.

The test set is small (six bugs in three small designs), so 18 of 18 is a good sign rather than
proof that it works on larger designs. To time a real call yourself (1 DeepSeek call):

```bash
time LOGICPILOT_NO_CACHE=1 ./logicpilot.sh logicpilot-tests/mux2_bug2.v logicpilot-tests/tb_mux2.v
```

## What the project found

- **Cordis evolution only changes instructions.** Every evolution (v0.0.1 to v0.0.6) only
  touched `skills/main/SKILL.md` and the version in `apm.yml`. Even a proposal that explicitly asked to change
  `bin/cordis-agent.mjs` came back with `changed_files: ['skills/main/SKILL.md']` and
  called the result an "instruction-only harness".
- **On its own, the harness made things up.** The runner makes a single chat call and can't run
  tools, so the first version invented simulator output that looked completely real. That's why
  `logicpilot.sh` runs the tools itself and only sends real output.
- **Giving the model the numbers fixed its math.** Once the script started computing the exact
  differences, the model stopped getting the adder pattern backwards.
- **Short, specific evolution requests work.** Two one-sentence requests turned the skill from
  "run iverilog and vvp" (v0.0.4) into an explain-only judge (v0.0.6) that never contradicts the
  script's verdict and uses LINE 0 when the module isn't at fault. Each request also runs as a
  normal task, and without real data the model invented an adder failure.
- **Automatic proposals can learn the test answers.** v0.0.7 came from a round 6 run's automatic
  proposal, which carried the adder test prompt, and its new rule used the adder bug as its
  example. `cordis-agent` has no switch to turn these proposals off, so the harness was rolled
  back to v0.0.6 to keep later rounds a blind test.
- **Every run also costs a GLM job.** Each `cordis-agent` run quietly submits an evolution
  proposal. The ones with long prompts failed with "GLM did not return a bootstrap JSON object";
  short ones went through.
