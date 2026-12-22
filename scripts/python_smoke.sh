#!/usr/bin/env bash
# Run after cargo build --locked --bins --examples. Requires maturin on PATH.
set -euo pipefail
cd "$(dirname "$0")/.."
unset PYTHONPATH
scratch=$(mktemp -d)
trap 'rm -rf "$scratch"' EXIT
python3 -m venv "$scratch/venv"
python="$scratch/venv/bin/python"
(
  cd bindings/python
  cargo fmt --all --check
  cargo clippy --all-targets --locked -- -D warnings
  maturin build --locked --interpreter "$python" --out "$scratch/wheels"
)
"$python" -m pip install --no-index "$scratch"/wheels/*.whl
"$python" -m unittest discover -s bindings/python/tests
"$python" scripts/python_smoke.py
for test in "$@"; do
  "$python" "$test"
done
