#!/usr/bin/env bash
# check_resources.sh — disk, memory and CPU load against warning/critical thresholds.
# Exit codes (Nagios style): 0 = OK, 1 = WARNING, 2 = CRITICAL, 3 = UNKNOWN.
set -euo pipefail

DISK_WARN=80 DISK_CRIT=90
MEM_WARN=80  MEM_CRIT=90
LOAD_WARN=80 LOAD_CRIT=100        # 1-minute load average as % of CPU cores

MEMINFO_FILE=${MEMINFO_FILE:-/proc/meminfo}
LOADAVG_FILE=${LOADAVG_FILE:-/proc/loadavg}
CPU_CORES=${CPU_CORES:-$(nproc)}

usage() {
  cat <<EOF
Usage: $(basename "$0") [options]

  -d WARN,CRIT   disk usage thresholds in %       (default: $DISK_WARN,$DISK_CRIT)
  -m WARN,CRIT   memory usage thresholds in %     (default: $MEM_WARN,$MEM_CRIT)
  -l WARN,CRIT   1-min load as % of CPU cores     (default: $LOAD_WARN,$LOAD_CRIT)
  -h             show this help

Exit codes: 0 OK, 1 WARNING, 2 CRITICAL, 3 UNKNOWN
EOF
}

unknown() {
  echo "UNKNOWN: $*" >&2
  exit 3
}

parse_pair() {  # "80,90" -> sets two variables by name
  local value=$1 warn_var=$2 crit_var=$3
  if [[ ! $value =~ ^[0-9]{1,9},[0-9]{1,9}$ ]]; then
    echo "error: thresholds must look like WARN,CRIT (got '$value')" >&2
    exit 3
  fi
  local warn=$((10#${value%,*})) crit=$((10#${value#*,}))
  (( warn < crit )) || unknown "WARN must be below CRIT"
  if [[ $warn_var != LOAD_WARN ]] && (( crit > 100 )); then
    unknown "disk and memory thresholds cannot exceed 100%"
  fi
  printf -v "$warn_var" '%d' "$warn"
  printf -v "$crit_var" '%d' "$crit"
}

while getopts ":d:m:l:h" opt; do
  case $opt in
    d) parse_pair "$OPTARG" DISK_WARN DISK_CRIT ;;
    m) parse_pair "$OPTARG" MEM_WARN MEM_CRIT ;;
    l) parse_pair "$OPTARG" LOAD_WARN LOAD_CRIT ;;
    h) usage; exit 0 ;;
    *) usage >&2; exit 3 ;;
  esac
done

worst=0

human() {  # KiB -> human readable (MiB / GiB / TiB)
  awk -v k="$1" 'BEGIN {
    split("MiB GiB TiB", u); v = k / 1024; i = 1
    while (v >= 1024 && i < 3) { v /= 1024; i++ }
    printf (v < 10 ? "%.1f %s" : "%.0f %s"), v, u[i]
  }'
}

report() {  # report LABEL VALUE WARN CRIT DETAIL
  local label=$1 value=$2 warn=$3 crit=$4 detail=$5 status=OK code=0
  if (( value >= crit )); then status=CRIT code=2
  elif (( value >= warn )); then status=WARN code=1
  fi
  (( code > worst )) && worst=$code
  printf '[%-4s] %-24s %3d%%  %s (warn %d%%, crit %d%%)\n' \
    "$status" "$label" "$value" "$detail" "$warn" "$crit"
}

# --- disk: every real filesystem ---
# df exits non-zero if any single mount is unreadable (e.g. a stale NFS share)
# but still prints the others, so only give up when it printed nothing at all.
disk_rows=$(df -P -k -x tmpfs -x devtmpfs -x squashfs -x efivarfs | tail -n +2) || true
[[ -n $disk_rows ]] || unknown "cannot read disk usage"
while read -r _ size used _ pct mount; do
  [[ $size =~ ^[0-9]+$ && $used =~ ^[0-9]+$ && $pct =~ ^[0-9]+%$ && -n $mount ]] ||
    unknown "missing or invalid disk usage data"
  report "disk $mount" "${pct%\%}" "$DISK_WARN" "$DISK_CRIT" \
    "$(human "$used") of $(human "$size") used"
done <<< "$disk_rows"

# --- memory: based on MemAvailable, like `free` ---
mem_total=$(awk '/^MemTotal:/ {print $2}' "$MEMINFO_FILE") || unknown "cannot read memory data"
mem_avail=$(awk '/^MemAvailable:/ {print $2}' "$MEMINFO_FILE") || unknown "cannot read memory data"
[[ $mem_total =~ ^[1-9][0-9]*$ && $mem_avail =~ ^[0-9]+$ ]] || unknown "invalid memory data"
(( mem_avail <= mem_total )) || unknown "invalid memory data"
mem_used_pct=$(( (mem_total - mem_avail) * 100 / mem_total ))
report "memory" "$mem_used_pct" "$MEM_WARN" "$MEM_CRIT" \
  "$(human $(( mem_total - mem_avail ))) of $(human "$mem_total") used"

# --- CPU: 1-minute load average relative to core count ---
read -r load1 _ < "$LOADAVG_FILE" || unknown "cannot read CPU load"
[[ $load1 =~ ^[0-9]+([.][0-9]+)?$ && $CPU_CORES =~ ^[1-9][0-9]*$ ]] ||
  unknown "invalid CPU load or core count"
load_pct=$(awk -v l="$load1" -v c="$CPU_CORES" 'BEGIN { printf "%d", l * 100 / c }')
report "cpu load (1m)" "$load_pct" "$LOAD_WARN" "$LOAD_CRIT" \
  "load $load1 on $CPU_CORES cores"

exit "$worst"
