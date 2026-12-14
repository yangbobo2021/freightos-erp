#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 yangbobo2021
# For the hosted Ubuntu 24.04 jobs only. Use the runner's signed Ubuntu
# sources without refreshing unrelated feeds. Leave its apt config intact.
set -euo pipefail
[[ "${GITHUB_ACTIONS:-}" == true && "${RUNNER_ENVIRONMENT:-}" == github-hosted ]]
source_list=/etc/apt/sources.list.d/ubuntu.sources
if [[ ! -s "$source_list" ]]; then
    echo "Missing Ubuntu 24.04 apt source configuration" >&2
    exit 1
fi
config=$(mktemp "$RUNNER_TEMP/apt-browser.XXXXXXXX")
trap 'rm -f -- "$config"' EXIT
cat >"$config" <<EOF
Dir::Etc::SourceList "$source_list";
Dir::Etc::SourceParts "-";
APT::Get::List-Cleanup "false";
Acquire::Retries "3";
EOF

# Keep Playwright's browser and dependency manifests on the same locked version.
sudo env APT_CONFIG="$config" "$(command -v node)" web/node_modules/@playwright/test/cli.js install-deps chromium
sudo env APT_CONFIG="$config" apt-get install -y --no-install-recommends fonts-noto-cjk "$@"
web/node_modules/.bin/playwright install chromium
