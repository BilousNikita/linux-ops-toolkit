import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
BIN = ROOT / "bin"
sys.path.insert(0, str(BIN))

import log_scan  # noqa: E402


def make_exe(path, body):
    path.write_text("#!/usr/bin/env bash\n" + body)
    path.chmod(path.stat().st_mode | stat.S_IEXEC)
    return path


def run(cmd, env=None):
    return subprocess.run(cmd, capture_output=True, text=True, env={**os.environ, **(env or {})})


# ---------- log_scan.py ----------

def test_sample_log_summary():
    lines = (ROOT / "examples" / "syslog.sample").read_text().splitlines()
    result = log_scan.scan(lines)
    assert result["totals"] == {"CRITICAL": 2, "ERROR": 8, "WARNING": 2}
    top = result["issues"][0]
    assert top["level"] == "CRITICAL" and "Out of memory" in top["message"]


def test_repeats_are_grouped_despite_different_pids_ips_and_ports():
    lines = [
        "Dec 18 09:01:12 web01 sshd[3101]: Failed password for root from 203.0.113.17 port 52211 ssh2",
        "Dec 18 09:01:15 web01 sshd[3104]: Failed password for root from 198.51.100.9 port 40000 ssh2",
    ]
    issues = log_scan.scan(lines)["issues"]
    assert len(issues) == 1 and issues[0]["count"] == 2 and issues[0]["first_line"] == 1


def test_min_level_filters_out_lower_levels():
    lines = ["app: WARNING disk almost full", "app: error writing file"]
    assert log_scan.scan(lines, "ERROR")["totals"] == {"CRITICAL": 0, "ERROR": 1, "WARNING": 0}


@pytest.mark.parametrize("text, expected", [
    ("Started Session 42 of user nikita.", 0),
    ("app: error writing file", 1),
    ("kernel: Kernel panic - not syncing", 2),
])
def test_exit_codes(tmp_path, text, expected):
    log = tmp_path / "x.log"
    log.write_text(text + "\n")
    assert log_scan.main([str(log)]) == expected


def test_stdin_input():
    proc = subprocess.run([sys.executable, str(BIN / "log_scan.py")],
                          input="svc: connection refused\n", capture_output=True, text=True)
    assert proc.returncode == 1 and "ERROR: 1" in proc.stdout


# ---------- check_services.sh ----------

FAKE_SYSTEMCTL = """
case "$2" in
  ssh)    printf 'LoadState=loaded\\nActiveState=active\\nSubState=running\\n' ;;
  cron)   printf 'LoadState=loaded\\nActiveState=inactive\\nSubState=dead\\n' ;;
  nginx)  printf 'LoadState=loaded\\nActiveState=failed\\nSubState=failed\\n' ;;
  *)      printf 'LoadState=not-found\\nActiveState=inactive\\nSubState=dead\\n' ;;
esac
"""


@pytest.fixture
def fake_systemctl(tmp_path):
    return str(make_exe(tmp_path / "systemctl", FAKE_SYSTEMCTL))


@pytest.mark.parametrize("services, expected_code, expected_text", [
    (["ssh"], 0, "[OK  ] ssh"),
    (["ssh", "cron"], 1, "[WARN] cron"),
    (["ssh", "nginx"], 2, "failed (failed)"),
    (["nosuch"], 2, "not found"),
])
def test_check_services(fake_systemctl, services, expected_code, expected_text):
    proc = run([str(BIN / "check_services.sh"), *services], env={"SYSTEMCTL": fake_systemctl})
    assert proc.returncode == expected_code
    assert expected_text in proc.stdout


def test_check_services_reads_list_from_file(fake_systemctl, tmp_path):
    services = tmp_path / "services.txt"
    services.write_text("# web stack\nssh\n\ncron   # scheduler\n")
    proc = run([str(BIN / "check_services.sh"), "-f", str(services)], env={"SYSTEMCTL": fake_systemctl})
    assert proc.returncode == 1 and "ssh" in proc.stdout and "cron" in proc.stdout


# ---------- check_resources.sh ----------

@pytest.fixture
def fake_system(tmp_path):
    make_exe(tmp_path / "df", """
echo "Filesystem 1024-blocks Used Available Capacity Mounted on"
echo "/dev/sda1 100000000 85000000 15000000 85% /"
echo "/dev/sdb1 200000000 20000000 180000000 10% /data"
""")
    meminfo = tmp_path / "meminfo"
    meminfo.write_text("MemTotal: 8000000 kB\nMemFree: 1000000 kB\nMemAvailable: 4000000 kB\n")
    loadavg = tmp_path / "loadavg"
    loadavg.write_text("1.00 0.80 0.60 2/300 12345\n")
    return {"PATH": f"{tmp_path}:{os.environ['PATH']}", "MEMINFO_FILE": str(meminfo),
            "LOADAVG_FILE": str(loadavg), "CPU_CORES": "4"}


def test_check_resources_default_thresholds(fake_system):
    proc = run([str(BIN / "check_resources.sh")], env=fake_system)
    assert proc.returncode == 1                        # disk / at 85% -> WARNING
    assert "[WARN] disk /" in proc.stdout
    assert "[OK  ] disk /data" in proc.stdout
    assert "[OK  ] memory" in proc.stdout and " 50%" in proc.stdout
    assert "[OK  ] cpu load (1m)" in proc.stdout and " 25%" in proc.stdout


def test_check_resources_custom_thresholds(fake_system):
    proc = run([str(BIN / "check_resources.sh"), "-m", "40,45"], env=fake_system)
    assert proc.returncode == 2 and "[CRIT] memory" in proc.stdout


def test_check_resources_rejects_bad_thresholds(fake_system):
    proc = run([str(BIN / "check_resources.sh"), "-d", "high"], env=fake_system)
    assert proc.returncode == 3 and "WARN,CRIT" in proc.stderr


@pytest.mark.parametrize("body", ["exit 1", "echo header", "echo header; echo 'invalid row'"])
def test_missing_disk_data_is_unknown(fake_system, tmp_path, body):
    make_exe(tmp_path / "df", body)
    proc = run([str(BIN / "check_resources.sh")], fake_system)
    assert proc.returncode == 3 and "disk" in proc.stderr


@pytest.mark.parametrize("pair", ["90,80", "50,50", "80,101"])
def test_invalid_disk_thresholds(fake_system, pair):
    assert run([str(BIN / "check_resources.sh"), "-d", pair], fake_system).returncode == 3


def test_decimal_thresholds_and_high_load(fake_system):
    result = run([str(BIN / "check_resources.sh"), "-d", "088,099", "-l", "400,800"], fake_system)
    assert result.returncode == 0 and not result.stderr


def test_no_services(fake_systemctl, tmp_path):
    path = tmp_path / "empty"
    path.write_text("# nothing configured\n")
    result = run([str(BIN / "check_services.sh"), "-f", str(path)], {"SYSTEMCTL": fake_systemctl})
    assert result.returncode == 3


def test_systemctl_unavailable(tmp_path):
    stub = make_exe(tmp_path / "systemctl", "exit 1")
    result = run([str(BIN / "check_services.sh"), "ssh"], {"SYSTEMCTL": str(stub)})
    assert result.returncode == 3 and "[UNKNOWN] ssh" in result.stdout


@pytest.mark.parametrize("key, value", [
    ("MEMINFO_FILE", "MemTotal: 1000 kB\n"),
    ("MEMINFO_FILE", "MemTotal: 1000 kB\nMemAvailable: 1100 kB\n"),
    ("LOADAVG_FILE", "unavailable\n"),
])
def test_invalid_metrics_are_unknown(fake_system, key, value):
    Path(fake_system[key]).write_text(value)
    assert run([str(BIN / "check_resources.sh")], fake_system).returncode == 3


def test_zero_cores_is_unknown(fake_system):
    fake_system["CPU_CORES"] = "0"
    assert run([str(BIN / "check_resources.sh")], fake_system).returncode == 3


def test_failed_service_outranks_unknown(tmp_path):
    fake = make_exe(tmp_path / "systemctl", """
case "$2" in
  nginx)  printf 'LoadState=loaded\\nActiveState=failed\\nSubState=failed\\n' ;;
  *)      echo "Failed to connect to bus" >&2; exit 1 ;;
esac
""")
    proc = run([str(BIN / "check_services.sh"), "nginx", "broken"], env={"SYSTEMCTL": str(fake)})
    assert proc.returncode == 2
    assert "[CRIT] nginx" in proc.stdout and "cannot query systemctl" in proc.stdout


def test_partial_df_failure_still_reports_readable_disks(fake_system, tmp_path):
    bin_dir = Path(fake_system["PATH"].split(":")[0])
    make_exe(bin_dir / "df", """
echo "Filesystem 1024-blocks Used Available Capacity Mounted on"
echo "/dev/sda1 100000000 50000000 50000000 50% /"
echo "df: /mnt/nfs: Stale file handle" >&2
exit 1
""")
    proc = run([str(BIN / "check_resources.sh")], env=fake_system)
    assert proc.returncode == 0 and "[OK  ] disk /" in proc.stdout
