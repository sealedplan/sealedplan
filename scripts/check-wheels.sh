#!/usr/bin/env bash
# Installs the built wheels in clean environments, outside the workspace, and imports them.
# Usage: scripts/check-wheels.sh <dist dir> [python version]
set -euo pipefail
dist=$(cd "$1" && pwd)
python=${2:-3.11}
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
cd "$tmp"

core=("$dist"/sealedplan-[0-9]*.whl)

check() { # <name> <python code> <wheel or requirement>...
  local name=$1 code=$2
  shift 2
  uv venv -q --python "$python" "$name"
  uv pip install -q --python "$name/bin/python" "$@"
  "$name/bin/python" -I -c "$code"
  echo "check-wheels: $name ok"
}

check core "import sealedplan.runtime, sealedplan.store
import sealedplan.providers.sql, sealedplan.providers.k8s
import sealedplan.providers.http, sealedplan.providers.terraform" "${core[0]}"
core/bin/sealedplan --help >/dev/null
check signing "import sealedplan.signing" "sealedplan[signing] @ file://${core[0]}"
check k8s "import sealedplan.providers.k8s_lightkube" "sealedplan[k8s] @ file://${core[0]}"
for module in sealedplan_mcp sealedplan_langgraph sealedplan_openai_agents; do
  wheel=("$dist/$module"-[0-9]*.whl)
  check "$module" "import $module" "${core[0]}" "${wheel[0]}"
done
