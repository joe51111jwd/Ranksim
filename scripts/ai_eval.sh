#!/bin/sh
# LLM relevance cross-validation delta, then the AI fix loop on a sample page.
# Prints the predicted results and the estimated cost of this run.
# Needs OPENROUTER_API_KEY, an OPENAI_API_KEY that starts with sk-or-,
# a normal OPENAI_API_KEY, or ANTHROPIC_API_KEY. Without a key the judge
# is not run and the cost is $0.

set -eu
cd "$(dirname "$0")/.."

if command -v python >/dev/null 2>&1; then
  PY=python
else
  PY=python3
fi

exec "$PY" -m aeo.ranksim ai-eval "$@"
