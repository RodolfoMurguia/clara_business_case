#!/usr/bin/env bash
# Convenience wrapper so ./start.sh data works from the repository root.
exec "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/app/start.sh" "$@"
