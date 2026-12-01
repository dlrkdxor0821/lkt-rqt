#!/usr/bin/env bash
set -e
# shellcheck disable=SC1091
source /opt/ros/humble/setup.bash
exec "$@"
