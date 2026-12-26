#!/usr/bin/env bash
set -euo pipefail
# Install only selected CLI providers, before the credentialed step.
providers=" ${RADAR_PROVIDER:-gemini} ${RADAR_REVIEW_PROVIDER:-} ${RADAR_VERIFY_PROVIDER:-} "
prefix="$RUNNER_TEMP/radar-tools"
packages=()
if [[ "$providers" == *" claude-code "* ]]; then packages+=('@anthropic-ai/claude-code@2.1.358'); fi
if [[ "$providers" == *" codex "* ]]; then packages+=('@openai/codex@0.180.0'); fi
if (( ${#packages[@]} )); then
  npm install --global --prefix "$prefix" --no-audit --no-fund "${packages[@]}"
  echo "$prefix/bin" >> "$GITHUB_PATH"
fi
