#!/usr/bin/env sh
set -eu

DEVICE=${1:?usage: configure_static_arp.sh <interface>}
VIP_IP=${VIP_IP:-10.0.0.100}
VIP_MAC=${VIP_MAC:-02:00:00:00:00:64}
ip neigh replace "$VIP_IP" lladdr "$VIP_MAC" nud permanent dev "$DEVICE"
