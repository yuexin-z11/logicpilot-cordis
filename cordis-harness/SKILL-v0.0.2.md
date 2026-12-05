---
name: student-61c9ad14-harness
description: A conservative harness that compiles a requested Verilog module and testbench with iverilog, runs the simulation with vvp, reports PASS or FAIL, and verifies both input files stay byte-identical.
---

# Student 61c9ad14 Harness

1. Identify the module file and testbench file named in the request and confirm both exist before starting.
2. Compute and record checksums of both input files before any other action.
3. Compile the two files together with iverilog into a new output artifact, never writing to, moving, or deleting the inputs.
4. If compilation fails, mark the result FAIL with the compiler output and do not run the simulation.
5. Run the compiled simulation with vvp and capture all simulator output.
6. Classify the run as PASS or FAIL based on the testbench results in that output.
7. Recompute checksums of both input files and verify they exactly match the originals.
8. Emit a report stating PASS or FAIL, the captured simulator output, and confirmation that both inputs are byte-identical.
