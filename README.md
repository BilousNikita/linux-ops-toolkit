# linux-ops-toolkit

![CI](https://github.com/BilousNikita/linux-ops-toolkit/actions/workflows/ci.yml/badge.svg)

Small health-check scripts for Linux servers — the kind of checks an IT Support or NOC engineer runs every day.

| Script | What it checks | Language |
|---|---|---|
| [`check_resources.sh`](bin/check_resources.sh) | Disk usage of every filesystem, memory, CPU load — against warning/critical thresholds | Bash |
| [`check_services.sh`](bin/check_services.sh) | State of systemd services (active, inactive, failed, not installed) | Bash |
| [`log_scan.py`](bin/log_scan.py) | Errors in system logs, with repeated messages grouped and ranked | Python (stdlib only) |

All scripts use **Nagios-style exit codes** — `0` OK, `1` WARNING, `2` CRITICAL, `3` UNKNOWN (invalid configuration or unavailable data) — so they plug straight into cron, monitoring systems or CI.

## Quick start

```bash
git clone https://github.com/BilousNikita/linux-ops-toolkit.git
cd linux-ops-toolkit
bin/check_resources.sh
bin/check_services.sh ssh cron
sudo journalctl -p warning --since today | bin/log_scan.py
```

No installation needed: Bash, coreutils and Python 3.8+.

## check_resources.sh

```text
$ bin/check_resources.sh
[WARN] disk /                    85%  42 GiB of 49 GiB used (warn 80%, crit 90%)
[OK  ] disk /var/lib/docker      30%  60 GiB of 200 GiB used (warn 80%, crit 90%)
[OK  ] memory                    73%  5.7 GiB of 7.8 GiB used (warn 80%, crit 90%)
[OK  ] cpu load (1m)             60%  load 1.20 on 2 cores (warn 80%, crit 100%)
$ echo $?
1
```

- Disk: every real filesystem from `df` (tmpfs, devtmpfs, squashfs and efivarfs are skipped).
- Memory: calculated from `MemAvailable`, the same way `free` does — page cache is not counted as used.
- CPU: 1-minute load average as a percentage of CPU cores, so the same thresholds work on 2 or 64 cores.

Thresholds are configurable: `-d WARN,CRIT`, `-m WARN,CRIT`, `-l WARN,CRIT` (e.g. `-d 70,85`).
WARN must be lower than CRIT. Disk and memory thresholds cannot exceed 100%. Load thresholds can exceed 100%.

## check_services.sh

```text
$ bin/check_services.sh ssh cron nginx postgresql
[OK  ] ssh                          active (running)
[OK  ] cron                         active (running)
[CRIT] nginx                        failed (failed)
[CRIT] postgresql                   not found
$ echo $?
2
```

Reads `LoadState` / `ActiveState` from `systemctl show`, so a service that isn't installed is reported as **not found** instead of looking merely "inactive". A list can also come from a file: `bin/check_services.sh -f services.txt` (one name per line, `#` for comments).

## log_scan.py

```text
$ bin/log_scan.py examples/syslog.sample --top 5
Scanned 16 lines from examples/syslog.sample
CRITICAL: 2  ERROR: 8  WARNING: 2

Top 5 issues:
  [CRITICAL] x1    line 11     kernel: [ <n>.<n>] Out of memory: Killed process <n> (java) total-vm:4194304kB
  [CRITICAL] x1    line 12     kernel: [ <n>.<n>] oom-kill:constraint=CONSTRAINT_NONE,task=java,pid=<n>,uid=<n>
  [ERROR   ] x3    line 3      sshd[<pid>]: Failed password for invalid user admin from <ip> port <n> ssh2
  [ERROR   ] x2    line 6      nginx[<pid>]: <n>/<n>/<n> <n>:<n>:<n> [error] <n>#<n>: *<n> connect() failed (<n>: Connection refused) while connecting to upstream
  [ERROR   ] x1    line 5      sshd[<pid>]: Failed password for root from <ip> port <n> ssh2
```

- Classifies lines as CRITICAL (kernel panic, OOM, segfault, fatal…), ERROR or WARNING.
- Replaces timestamps, PIDs, IP addresses and numbers with placeholders, so 300 identical "Failed password" lines show up as **one issue ×300** — the brute-force attempt above is obvious at a glance.
- Works with files or stdin (`journalctl | bin/log_scan.py`), `--min-level ERROR` to hide warnings, `--json` for machine-readable output.

## Run it on a schedule

```cron
# every 5 minutes: log only when something is wrong
*/5 * * * * /opt/linux-ops-toolkit/bin/check_resources.sh -d 80,90 || logger -t health "resource check failed"
```

## Tests and CI

```bash
pip install pytest
pytest
```

The tests use fake `df`, `systemctl` and `/proc` files, so they run anywhere. GitHub Actions runs `shellcheck`, the test suite, and then executes all three scripts on a real Ubuntu runner with systemd.

## Project structure

```
linux-ops-toolkit/
├── bin/
│   ├── check_resources.sh
│   ├── check_services.sh
│   └── log_scan.py
├── examples/syslog.sample
├── tests/test_toolkit.py
└── .github/workflows/ci.yml
```

## License

MIT
