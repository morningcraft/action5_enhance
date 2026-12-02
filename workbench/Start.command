#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
exec node workbench/local-server.mjs "$@"
