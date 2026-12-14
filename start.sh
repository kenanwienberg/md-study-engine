#!/usr/bin/env sh
set -eu
cd "$(dirname "$0")"
export PATH="$HOME/.local/bin:$HOME/.cargo/bin:$PATH"
exec uv run mock-exam
