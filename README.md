# LogicPilot

Course project (slot C12, chips and computer architecture): a Cordis harness that simulates a
Verilog module with its testbench and explains the most likely bug when tests fail.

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

Correct designs report PASS without any model call; broken designs use one DeepSeek call.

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
