#!/usr/bin/env bash
# Same browser pin as beta CI, installed outside the source checkout.
set -euo pipefail
prefix="$RUNNER_TEMP/dcm-compat-browser"
npm install --prefix "$prefix" --no-save --no-package-lock playwright@1.62.1
export NODE_PATH="$prefix/node_modules"
"$prefix/node_modules/.bin/playwright" install --with-deps --only-shell chromium
node -e 'require("playwright").chromium.launch().then(browser => browser.close())'
echo "NODE_PATH=$NODE_PATH" >> "$GITHUB_ENV"
