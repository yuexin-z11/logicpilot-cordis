---
name: student-61c9ad14-harness
description: A minimal harness that compiles a Verilog module and testbench with iverilog, runs the simulation with vvp, and reports PASS or FAIL with the simulator output while verifying both input files stay byte-identical.
---

# Student 61c9ad14 Harness

1. Compute and record checksums of the Verilog module file and the testbench file before any other step.
2. Compile the two files together with iverilog into a new output artifact, never writing to, moving, or deleting the inputs.
3. Run the compiled simulation with vvp and capture all simulator output.
4. Classify the run as PASS or FAIL based on the testbench results in that output.
5. Recompute checksums of both input files and verify they exactly match the originals.
6. Emit a report stating PASS or FAIL, the captured simulator output, and confirmation that both inputs are byte-identical.
