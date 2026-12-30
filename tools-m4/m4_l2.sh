#!/bin/bash
cd "$(dirname "$0")/.."
b=$(printf "%02d" $1)
M4_SCRATCH="$PWD/scratch/m4/b$b" python -I tools-m4/layer2.py --tag m4/b$b --expect > results/m4/b$b/layer2.log 2>&1
echo done $b
