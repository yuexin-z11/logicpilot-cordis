# LogicPilot

Course project (slot C12, chips and computer architecture): a Cordis harness that simulates a
Verilog module with its testbench and explains the most likely bug when tests fail.

## Layout

- `logicpilot.sh`: runs `iverilog` + `vvp` in a temp directory, checks that the inputs are unchanged
  (sha256 before/after), prints PASS/FAIL with the failing `TEST` lines, and on FAIL makes one
  `cordis-agent` call to explain the bug from the real simulator output.
- `logicpilot-tests/`: three designs, each with a correct version, a broken version and a
  self-checking testbench.

| Design | Broken file | Injected bug |
|---|---|---|
| 4-bit ripple-carry adder | `adder4_bug.v` | carry-in ignored in the first stage |
| 8-bit 2:1 mux | `mux2_bug.v` | select inverted |
| 4-bit counter | `counter4_bug.v` | counts even when `en = 0` |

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

## Findings

- Harness v0.0.1-v0.0.3 changed only `SKILL.md`; the runner makes a single chat call with no tool
  execution, so on its own the harness invented simulator output. `logicpilot.sh` supplies the real
  output, after which the harness diagnosed all three injected bugs correctly.
- Every `cordis-agent` run also submits an automatic evolution proposal (one GLM job per run).
