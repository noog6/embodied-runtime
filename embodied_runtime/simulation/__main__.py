"""Offline benchmark. No runtime, Job database, hardware backend or provider."""

import argparse
import asyncio
import json

from . import benchmark

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--candidates", type=int, default=0)
parser.add_argument("--seed", type=int, default=7)
args = parser.parse_args()
try:
    print(json.dumps(asyncio.run(benchmark(args.candidates, args.seed)), indent=2, allow_nan=False))
except (OSError, RuntimeError, ValueError) as exc:
    parser.error(str(exc))
