# Verification

Seven regression tests passed with real Yosys, ABC and Icarus in the Linux ARM64 test container. APM's frozen install and Cordis entry point were checked using the macOS closed-beta tools.

The short recipe passed both proof engines on all six original combinational circuits. LUT counts were 8, 14, 56, 7, 7 and 32 in the fixture order. The Icarus testbench passed for the example and detected the injected failing testbench.

GEPA 0.1.4 evaluated five offline recipe proposals with 28 total case evaluations, including holdout. The selected candidate was `dc2 dch`. It improved the mean validation objective from 0.043651 to 0.049359, then failed the holdout gate.

| Held-out circuit | Short recipe LUTs / depth | Candidate LUTs / depth | Proofs |
|---|---:|---:|---|
| parity-mux | 7 / 3 | 8 / 3 | Both pass |
| compare | 32 / 5 | 27 / 6 | Both pass |

The harness kept the short recipe. This run made zero provider requests. Published FlowTune and BOiLS comparisons and beta-server signing were outside this verification.
