#!/usr/bin/env bash
# check_services.sh — report the state of systemd services.
# Exit codes: 0 = all active, 1 = some inactive/starting, 2 = some failed or not found, 3 unknown.
set -uo pipefail

SYSTEMCTL=${SYSTEMCTL:-systemctl}

usage() {
  cat <<EOF
Usage: $(basename "$0") SERVICE [SERVICE...]
       $(basename "$0") -f FILE          (one service per line, # for comments)

Examples:
  $(basename "$0") ssh cron nginx
  $(basename "$0") -f services.txt

Exit codes: 0 all active, 1 some inactive, 2 some failed or not found, 3 unknown
EOF
}

if [[ $# -eq 0 ]]; then usage >&2; exit 3; fi
if [[ $1 == "-h" || $1 == "--help" ]]; then usage; exit 0; fi

services=()
if [[ $1 == "-f" ]]; then
  [[ -r ${2:-} ]] || { echo "error: cannot read file '${2:-}'" >&2; exit 3; }
  while IFS= read -r line || [[ -n $line ]]; do
    line=${line%%#*}; line=${line//[[:space:]]/}
    [[ -n $line ]] && services+=("$line")
  done < "$2"
else
  services=("$@")
fi

if (( ${#services[@]} == 0 )); then
  echo "UNKNOWN: no services configured" >&2
  exit 3
fi

if ! command -v "$SYSTEMCTL" >/dev/null 2>&1; then
  echo "error: $SYSTEMCTL not found — this script needs systemd" >&2
  exit 3
fi

# Severity order for the overall result: OK < WARNING < UNKNOWN < CRITICAL,
# so a confirmed failure is never hidden behind an UNKNOWN.
rank() { case $1 in 0) echo 0 ;; 1) echo 1 ;; 3) echo 2 ;; 2) echo 3 ;; esac; }
worst=0
update_worst() { (( $(rank "$1") > $(rank "$worst") )) && worst=$1; return 0; }

for svc in "${services[@]}"; do
  load="" active="" sub=""
  if ! properties=$("$SYSTEMCTL" show "$svc" -p LoadState -p ActiveState -p SubState); then
    printf '[%-4s] %-28s %s\n' "UNKNOWN" "$svc" "cannot query systemctl"
    update_worst 3
    continue
  fi
  while IFS='=' read -r key value; do
    case $key in
      LoadState)   load=$value ;;
      ActiveState) active=$value ;;
      SubState)    sub=$value ;;
    esac
  done <<< "$properties"

  if [[ $load == not-found ]]; then
    status=CRIT code=2 detail="not found"
  elif [[ -z $load || -z $active ]]; then
    status=UNKNOWN code=3 detail="incomplete systemctl response"
  else
    case $active in
      active)                            status=OK   code=0 ;;
      inactive|activating|deactivating|reloading) status=WARN code=1 ;;
      *)                                 status=CRIT code=2 ;;   # failed
    esac
    detail="$active ($sub)"
  fi
  update_worst "$code"
  printf '[%-4s] %-28s %s\n' "$status" "$svc" "$detail"
done

exit "$worst"
