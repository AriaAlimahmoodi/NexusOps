#!/bin/bash
# This script is mounted directly into the Linux certificate container.
set -euo pipefail

if [[ -f /node-tls/node.crt && -f /node-tls/node.key && -f /public-ca/ca.crt ]]; then
    exit 0
fi
if [[ -e /node-tls/node.crt || -e /node-tls/node.key || -e /public-ca/ca.crt ]]; then
    echo "Incomplete TLS volumes; restore the matching certificate and CA before starting." >&2
    exit 1
fi

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
bin/elasticsearch-certutil ca --silent --pem --out "$work/ca.zip"
unzip -q "$work/ca.zip" -d "$work"
bin/elasticsearch-certutil cert --silent --pem --name node \
    --ca-cert "$work/ca/ca.crt" --ca-key "$work/ca/ca.key" \
    --dns elasticsearch,localhost --ip 127.0.0.1 --out "$work/node.zip"
unzip -q "$work/node.zip" -d "$work"

install -o 1000 -g 0 -m 0640 "$work/node/node.key" /node-tls/node.key
install -m 0644 "$work/node/node.crt" /node-tls/node.crt
install -m 0644 "$work/ca/ca.crt" /public-ca/ca.crt
