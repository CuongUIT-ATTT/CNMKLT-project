#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
: "${CC:=gcc}"
mkdir -p build
"$CC" -O2 -Wall -Wextra -o build/tc1b-fast-backend tools/tc1b/fast_backend.c
"$CC" -O2 -Wall -Wextra -o build/tc1b-fast-client tools/tc1b/fast_client.c -lm
echo "Compiled build/tc1b-fast-backend and build/tc1b-fast-client"
