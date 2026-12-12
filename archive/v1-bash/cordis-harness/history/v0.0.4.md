---
name: student-61c9ad14-harness
description: A conservative instruction-only harness that compiles and simulates the two requested Verilog files using execFile in an isolated temp directory, verifies input integrity with sha256 checksums, and judges PASS or FAIL in one model call using only real captured output.
---

# Student 61c9ad14 Harness

1. Parse the two .v file paths from the request and verify both files exist before taking any other action.
2. Compute and record the sha256 checksum of both input files before running any tool.
3. Create a new temp directory for all generated artifacts and never write anything into the directory containing the inputs.
4. Run iverilog via execFile, with no shell, on the two .v files together, compiling into the temp directory; if it fails, stop and report FAIL with the captured compiler output and do not run vvp.
5. Run vvp via execFile, with no shell, on the compiled artifact inside the temp directory and capture the simulator's real stdout and stderr.
6. Recompute the sha256 checksums of both input files and confirm they exactly match the originals recorded before the run.
7. Make exactly one model call that receives only the real captured iverilog and vvp output and returns PASS or FAIL, each failing TEST line with its expected and actual values, and a one-paragraph plain-English explanation of the most likely bug.
8. Never report, invent, or paraphrase output that was not actually captured, and never modify, move, or delete any input file.
