# Research and benchmark design

| Reference | Relationship to LogicPilot |
|---|---|
| [LogicPilot source](https://github.com/yuexin-z11/logicpilot-cordis/tree/bfec942879754b6e53b42342aa504a803d560feb) | Starting idea for an ABC recipe loop and an Icarus feedback workflow. This package contains a new implementation and new fixtures. The referenced revision showed no declared repository license. |
| [FlowTune paper](https://arxiv.org/abs/2202.07721) · [code](https://github.com/Yu-Maryland/FlowTune) | Closest adaptive synthesis baseline. It uses domain-specific multi-armed bandits to explore transformation sequences. This is the first head-to-head comparison to run. |
| [BOiLS paper](https://arxiv.org/abs/2111.06178) · [code](https://github.com/huawei-noah/HEBO/tree/master/BOiLS) | Matched-budget comparator. It searches synthesis sequences with Bayesian optimization. |
| [OpenABC-D dataset and tools](https://github.com/NYU-MLDA/OpenABC) | Public logic circuits and synthesis traces. Use identical initial circuits and create group-disjoint splits by design family. |
| [AutoChip paper](https://arxiv.org/abs/2411.11856) · [code](https://github.com/shailja-thakur/AutoChip) | Adjacent baseline for Verilog repair with compiler and simulation feedback. Its reported results apply to generation and repair. |
| [VerilogCoder paper](https://arxiv.org/abs/2408.08927) · [code](https://github.com/NVlabs/VerilogCoder) | Adjacent baseline for RTL generation with planning and waveform feedback. |
| [GEPA paper](https://arxiv.org/abs/2507.19457) · [implementation](https://github.com/gepa-ai/gepa) | Local reflective search with a fixed evaluator and separately gated release evidence. |

For a matched comparison, freeze the ABC build, LUT mapper, initial designs, allowlist, recipe length, and proof conditions. Compare the short stock recipe, uniform search, FlowTune, BOiLS, and GEPA at the same number of tool evaluations, including failures. Report per-design Pareto results, proof pass rate and total wall time. A FlowTune or BOiLS score from the paper uses its own target and tool configuration.
