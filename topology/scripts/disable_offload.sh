#!/usr/bin/env sh
set -eu

DEVICE=${1:?usage: disable_offload.sh <interface>}
ethtool -K "$DEVICE" tx off rx off tso off gso off gro off lro off
