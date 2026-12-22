#!/bin/sh
# Lists every address the program talks to while it loads the demo, answers and makes a backup, by watching its system calls.
#   sh tests/network.sh        (needs strace and an installation made by `sb init`)
set -eu
unset http_proxy https_proxy all_proxy HTTP_PROXY HTTPS_PROXY ALL_PROXY 2>/dev/null || true   # a proxy would hide the real address
log=$(mktemp)
for step in "demo" "ask|When does the bakery open?" "coverage" "backup|$log.age"; do
    command=${step%%|*} argument=${step#*|}
    if [ "$command" = "$argument" ]; then set -- "$command"; else set -- "$command" "$argument"; fi
    strace -f -qq -e trace=connect,sendto,sendmsg -o "$log.part" .venv/bin/sb "$@" >/dev/null
    cat "$log.part" >>"$log"
done
echo "addresses contacted:"
grep -oE 'sin6?_port=htons\([0-9]+\), (sin_addr=inet_addr\("[^"]+"\)|.*inet_pton\(AF_INET6, "[^"]+")' "$log" |
    sed -E 's/.*htons\(([0-9]+)\).*"([^"]+)".*/\2 port \1/' | sort | uniq -c
outside=$(grep -E 'inet_addr|inet_pton' "$log" | grep -vE '"(127\.[0-9.]+|::1)"' || true)
rm -f "$log" "$log.part" "$log.age"
if [ -n "$outside" ]; then echo "OUTSIDE THIS MACHINE:"; echo "$outside"; exit 1; fi
echo "nothing left this machine"
