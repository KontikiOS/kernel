#!/bin/bash -p
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 KontikiOS contributors

# Give only the reader's NCM interface a temporary host address.
set -euo pipefail
export LC_ALL=C PATH=/usr/bin:/bin
umask 077
if [[ $EUID != 0 || ! ${1:-} =~ ^[0-9]+-[0-9]+(\.[0-9]+)*$ ]] ||
   ! { (( $# == 1 )) || [[ $# == 2 && $1 == 3-3 && $2 == --fastboot-quirk ]]; }; then
    echo "Usage: sudo $0 READER_USB_PORT (or: sudo $0 3-3 --fastboot-quirk)" >&2
    exit 2
fi

port=/sys/bus/usb/devices/$1
timeout_seconds=600
[[ $# == 1 ]] || timeout_seconds=180
addr=192.168.249.1/30
added=0
raised=0
nm_changed=0
quirk_changed=0
quirks=/sys/module/usbcore/parameters/quirks
quirk=18d1:d00d:k
same_iface() {
    [[ $(cat "$net/ifindex" 2>/dev/null) == "$ifindex" ]]
}
restore_quirk() {
    (( quirk_changed )) || return 0
    if [[ $(cat "$quirks") != "$quirk" ]]; then
        quirk_changed=0
        echo 'STOP: USB quirks changed; not overwriting' >&2
        return 1
    fi
    printf '\000' > "$quirks" && [[ -z $(cat "$quirks") ]] || return 1
    quirk_changed=0
    echo 'RESTORED: Fastboot USB quirk cleared'
}
cleanup() {
    local rc=0
    if (( added )) && same_iface; then ip -4 addr del "$addr" dev "$iface" || rc=1; fi
    if (( raised )) && same_iface; then ip link set dev "$iface" down || rc=1; fi
    if (( nm_changed )) && same_iface; then
        nmcli -w 2 device set "$iface" managed reset || rc=1
    fi
    restore_quirk || rc=1
    return "$rc"
}
trap cleanup EXIT
trap 'exit 1' HUP INT TERM

check_routes() {
    local skip_iface=${1:-}
    ip -j -4 route show table all | python3 -I -c '
import ipaddress, json, sys
skip = sys.argv[1]
link = ipaddress.ip_network("192.168.249.0/30")
for route in json.load(sys.stdin):
    if skip and route.get("dev") == skip:
        continue
    dst = route.get("dst", "default")
    if dst != "default" and link.overlaps(ipaddress.ip_network(dst, strict=False)):
        raise SystemExit("STOP: overlapping host route")
' "$skip_iface"
}

usb_id=$(cat "$port"/{idVendor,idProduct} 2>/dev/null || true)
case "$usb_id" in
    $'18d1\n4ee2') need_fastboot_quirk=1 ;;
    $'1d6b\n0104') need_fastboot_quirk=0 ;;
    *) echo "STOP: expected BOOX Android (18d1:4ee2) or NCM (1d6b:0104) on port $1" >&2; exit 1 ;;
esac
if (( $# == 2 )); then
    exec 9>/run/kontikios-ncm.lock
    flock -n 9 || { echo 'STOP: another autonomous watcher is active' >&2; exit 1; }
    if (( need_fastboot_quirk )); then
        check_routes
        before=$(cat "$quirks")
        [[ -z $before ]] || { echo 'STOP: USB quirks already set; no change' >&2; exit 1; }
        printf %s "$quirk" > "$quirks"
        quirk_changed=1
        [[ $(cat "$quirks") == "$quirk" ]]
    else
        echo "INFO: BOOX NCM already enumerated on port $1; reattaching without fastboot quirk"
    fi
fi
deadline=$((SECONDS+timeout_seconds))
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
            restore_quirk
            (( $# == 1 )) || deadline=$((SECONDS+2400))
            cur_v4=$(ip -4 -o addr show dev "$iface")
            if [[ -z $cur_v4 ]]; then
                check_routes
            elif [[ " $cur_v4 " == *" $addr "* ]]; then
                check_routes "$iface"
            else
                echo 'STOP: gadget interface already has unexpected IPv4' >&2
                exit 1
            fi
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
            if [[ -z $cur_v4 ]]; then
                ip -4 addr add "$addr" dev "$iface"; added=1
            fi
            echo 'LINK: BOOX NCM ready for SSH'
            received=0
            while (( SECONDS < deadline )) && same_iface; do
                addresses=$(ip -4 -o addr show dev "$iface" 2>/dev/null) || addresses=
                if [[ " $addresses " != *" $addr "* ]]; then
                    same_iface || break
                    echo 'STOP: BOOX NCM address lost while interface is present' >&2
                    exit 1
                fi
                if (( ! received )) && curl -q --noproxy '*' --interface "$iface" \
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
