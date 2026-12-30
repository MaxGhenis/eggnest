#!/usr/bin/env bash
# Install the Axiom rules engine and rulespec-uk at the versions Eggnest runs.
#
# Usage: install_axiom.sh DIRECTORY   (Linux x86_64; needs curl, git, tar, xz)
#
# CI and the Modal image (modal_app.py) both run this script, so production
# gets the engine and rules the tests ran. To change either version, change it
# here and re-record the UK fixture (record_uk_drawdown_fixture.py).
#
# DIRECTORY must not hold an earlier install. Leaves
# DIRECTORY/engine/axiom-rules-engine and DIRECTORY/rulespec-uk, and
# prints the two environment variables that point Eggnest at them. The engine
# takes only the canonical path of a real directory named rulespec-uk.
set -euo pipefail

ENGINE_TAG=v0.2.2
ENGINE_SHA256=76565685230d64edf33e4205f01f77c57ef341ba2d3cf75dc967fc12c883f1f4
RULESPEC_UK_SHA=932390fa793d473cfdb0ff1b52a0b038cabeda41

mkdir -p "$1"
root="$(cd "$1" && pwd -P)"
cd "$root"

# Stop here if either is already installed, so an old copy can't stay in use.
mkdir engine rulespec-uk

name=axiom-rules-engine-x86_64-unknown-linux-gnu
curl -fsSL --retry 3 -o engine.tar.xz \
  "https://github.com/TheAxiomFoundation/axiom-rules-engine/releases/download/${ENGINE_TAG}/${name}.tar.xz"
echo "${ENGINE_SHA256}  engine.tar.xz" | sha256sum --check >&2
tar -xJf engine.tar.xz --strip-components=1 -C engine
rm engine.tar.xz

git -C rulespec-uk init -q
git -C rulespec-uk remote add origin https://github.com/TheAxiomFoundation/rulespec-uk.git
git -C rulespec-uk fetch -q --depth 1 origin "$RULESPEC_UK_SHA"
git -C rulespec-uk checkout -q FETCH_HEAD

# Fail here, not on a visitor's request, if the engine can't run or can't
# read the rules.
engine/axiom-rules-engine capabilities >&2
engine/axiom-rules-engine compile \
  --program "$root/rulespec-uk/uk/statutes/ukpga/2007/3/10.yaml" \
  --rulespec-root "$root/rulespec-uk" --output /dev/null >&2

echo "EGGNEST_AXIOM_ENGINE_BIN=$root/engine/axiom-rules-engine"
echo "EGGNEST_RULESPEC_UK_ROOT=$root/rulespec-uk"
