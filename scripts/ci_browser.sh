#!/usr/bin/env bash
# Keep node_modules outside the checkout and expose it to node -e in pytest.
set -euo pipefail
prefix="$RUNNER_TEMP/dcm-browser"
npm install --prefix "$prefix" --no-save --no-package-lock playwright@1.62.1
export NODE_PATH="$prefix/node_modules"
"$prefix/node_modules/.bin/playwright" install --with-deps --only-shell chromium
node -e 'require("playwright").chromium.launch().then(browser => browser.close())'
echo "NODE_PATH=$NODE_PATH" >> "$GITHUB_ENV"
