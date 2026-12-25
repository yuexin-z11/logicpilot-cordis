# boils_worker: runs the BOiLS optimizer (Casmopolitan + SSK GP) in the pinned Python 3.8 venv;
# it prints one {"x": [...]} line per suggestion and reads back {"y": qor} (stdlib + BOiLS only)
import json
import os
import random
import sys
import types


def main():
    # argv: BOiLS root, seed, number of suggestions, sequence length, alphabet size,
    # optional CUDA device (missing or negative = CPU)
    root, seed, total, length, alphabet = sys.argv[1], *map(int, sys.argv[2:6])
    device = int(sys.argv[6]) if len(sys.argv) > 6 else -1
    # keep the protocol on the real stdout; BOiLS prints progress, which goes to stderr
    proto = os.fdopen(os.dup(1), "w", buffering=1)
    os.dup2(2, 1)
    # sentence_transformers is only used by the optional s-bert kernel; stub the import
    stub = types.ModuleType("sentence_transformers")
    stub.SentenceTransformer = object
    sys.modules["sentence_transformers"] = stub
    sys.path.insert(0, root)
    import numpy as np
    import torch
    from resources.casmopolitan.bo.optimizer import Optimizer

    # seeding as in MultiBoilsExp.run, plus Python's random, which the local search also uses
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)
    # settings from core/algos/bo/boils/multiseq_boils_exp.sh (the paper's BOiLS run)
    optim = Optimizer(
        config=np.array([alphabet] * length), n_init=20, use_ard=True, acq="ei",
        kernel_type="ssk", noise_variance=None, standardise=True, input_transformation=None,
        failtol=40, length_init_discrete=max(1, int(0.666 * length)), alphabet_size=alphabet,
        length_max_discrete=length, device=device if device >= 0 else None)
    for _ in range(total):
        x = optim.suggest(n_suggestions=1)
        proto.write(json.dumps({"x": [int(v) for v in np.asarray(x).astype(int).flatten()]}) + "\n")
        reply = json.loads(sys.stdin.readline() or '{"stop": true}')
        if reply.get("stop"):
            break
        optim.observe(x, np.array([reply["y"]]))
    proto.write(json.dumps({"done": True}) + "\n")


if __name__ == "__main__":
    main()
