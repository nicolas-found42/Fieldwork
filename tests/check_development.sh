#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
workspace=$(mktemp -d "${TMPDIR:-/tmp}/fieldwork-development.XXXXXX")
trap 'rmdir "$workspace"' EXIT
python3 -m unittest discover -s tests
node --test tests/*.test.mjs
python3 -m harness --data "$workspace"
python3 tests/development_citations.py
