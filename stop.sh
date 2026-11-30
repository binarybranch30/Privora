#!/usr/bin/env bash
# Stop everything start.sh started.
exec "$(cd "$(dirname "$0")" && pwd)/start.sh" --stop
