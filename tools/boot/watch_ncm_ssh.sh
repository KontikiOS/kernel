#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 KontikiOS contributors

# Give only the reader's NCM interface a temporary host address.
set -euo pipefail
export LC_ALL=C PATH=/usr/bin:/bin
umask 077
if [[ $EUID != 0 || $# != 1 || ! $1 =~ ^[0-9]+-[0-9]+(\.[0-9]+)*$ ]]; then
    echo "Usage: sudo bash $0 READER_USB_PORT" >&2
    exit 2
fi

port=/sys/bus/usb/devices/$1
timeout_seconds=600
deadline=$((SECONDS+timeout_seconds))
addr=192.168.249.1/30
added=0
raised=0
nm_changed=0
same_iface() {
    [[ $(cat "$net/ifindex" 2>/dev/null) == "$ifindex" ]]
}
cleanup() {
    local rc=0
    if (( added )) && same_iface; then ip -4 addr del "$addr" dev "$iface" || rc=1; fi
    if (( raised )) && same_iface; then ip link set dev "$iface" down || rc=1; fi
    if (( nm_changed )) && same_iface; then
        nmcli -w 2 device set "$iface" managed reset || rc=1
    fi
    return "$rc"
}
trap cleanup EXIT
trap 'exit 1' HUP INT TERM

check_routes() {
    ip -j -4 route show table all | python3 -c '
import ipaddress, json, sys
link = ipaddress.ip_network("192.168.249.0/30")
for route in json.load(sys.stdin):
    dst = route.get("dst", "default")
    if dst != "default" and link.overlaps(ipaddress.ip_network(dst, strict=False)):
        raise SystemExit("STOP: overlapping host route")
'
}

[[ $(cat "$port"/{idVendor,idProduct} 2>/dev/null) == $'18d1\n4ee2' ]]
check_routes
echo "READY: waiting for BOOX NCM on port $1"
shopt -s nullglob
while (( SECONDS < deadline )); do
    if [[ $(cat "$port"/{idVendor,idProduct} 2>/dev/null) == $'1d6b\n0104' ]]; then
        nets=("$port":*/net/*)
        (( ${#nets[@]} <= 1 )) || { echo 'STOP: ambiguous gadget interfaces' >&2; exit 1; }
        if (( ${#nets[@]} == 1 )); then
            net=${nets[0]}
            iface=${net##*/}
            driver=$(readlink -f "$net/device/driver")
            [[ ${driver##*/} == cdc_ncm && $iface =~ ^[a-zA-Z0-9_.-]+$ ]]
            ifindex=$(cat "$net/ifindex")
            check_routes
            [[ -z $(ip -4 -o addr show dev "$iface") ]] ||
                { echo 'STOP: gadget interface already has IPv4' >&2; exit 1; }
            if command -v nmcli >/dev/null && [[ $(nmcli -w 2 -g RUNNING general status) == running ]]; then
                # DHCP failure on the host can remove the reader's static address.
                case "$(nmcli -w 2 -g GENERAL.NM-MANAGED device show "$iface")" in
                    yes)
                        same_iface
                        nmcli -w 2 device set "$iface" managed no
                        nm_changed=1
                        ;;
                    no) ;;
                    *) echo 'STOP: cannot determine NetworkManager device state' >&2; exit 1 ;;
                esac
                [[ $(nmcli -w 2 -g GENERAL.NM-MANAGED device show "$iface") == no ]] ||
                    { echo 'STOP: NetworkManager still manages the gadget' >&2; exit 1; }
                echo 'NetworkManager: BOOX NCM is unmanaged for this session'
            fi
            same_iface
            flags=$(cat "$net/flags")
            if (( (flags & 1) == 0 )); then ip link set dev "$iface" up; raised=1; fi
            ip -4 addr add "$addr" dev "$iface"; added=1
            echo 'LINK: BOOX NCM ready for SSH'
            received=0
            while (( SECONDS < deadline )) && same_iface; do
                addresses=$(ip -4 -o addr show dev "$iface" 2>/dev/null) || addresses=
                if [[ " $addresses " != *" $addr "* ]]; then
                    same_iface || break
                    echo 'STOP: BOOX NCM address lost while interface is present' >&2
                    exit 1
                fi
                if (( ! received )) && curl --noproxy '*' --interface "$iface" \
                    --connect-timeout 1 --max-time 2 --fail --silent http://192.168.249.2:8080/; then
                    echo 'HTTP received'
                    received=1
                fi
                sleep 1
            done
            echo 'NCM observer finished'
            exit 0
        fi
    fi
    sleep 1
done
echo "STOP: NCM not detected within $timeout_seconds s" >&2
exit 1
