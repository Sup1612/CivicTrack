#!/usr/bin/env bash
# Usage: ./scripts/verify_member.sh m1|m2|m3|m4
# Runs the AUTOMATED part of a member's checklist. Manual items live in docs/members/MEMBER_<N>.md section "Verification checklist".
set -uo pipefail
M="${1:?usage: verify_member.sh m1|m2|m3|m4}"
N="${M#m}"; FAIL=0
step() { echo; echo "==> $1"; shift; "$@" || { echo "FAILED: $*"; FAIL=1; }; }
if command -v uv >/dev/null 2>&1; then
  RUN=(uv run)
else
  echo "uv not found; using the active Python environment (install requirements first)."
  RUN=()
fi
step "contract fixtures"       "${RUN[@]}" python -m pytest tests/contract -q
if [[ "$M" == "m4" ]]; then
  step "typecheck"             pnpm -r typecheck
  step "lint"                  pnpm -r lint
  step "unit tests"            pnpm -r test --run
else
  if [[ ${#RUN[@]} -gt 0 ]]; then
    step "ruff (owned paths)"  "${RUN[@]}" ruff check $(grep -E "^/(services|libs|scripts|infra)" .github/CODEOWNERS | grep -i "@m${N}" | awk '{print $1}' | sed 's|^/||' | tr '\n' ' ')
    step "pytest -m $M"        "${RUN[@]}" python -m pytest -m "$M" -q
  else
    step "ruff (owned paths)"  ruff check $(grep -E "^/(services|libs|scripts|infra)" .github/CODEOWNERS | grep -i "@m${N}" | awk '{print $1}' | sed 's|^/||' | tr '\n' ' ')
    step "pytest -m $M"        python -m pytest -m "$M" -q
  fi
fi
echo; [[ $FAIL -eq 0 ]] && echo "AUTOMATED CHECKS PASSED for $M. Now tick the manual items in docs/members/MEMBER_${N}*.md" || { echo "SOME CHECKS FAILED for $M"; exit 1; }
