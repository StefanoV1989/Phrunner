#!/usr/bin/env bash
set -euo pipefail
mkdir -p results
for f in php/*.php; do php -l "$f"; done
python3 -m py_compile scripts/compare.py
bash -n scripts/prepare.sh
bash -n scripts/get-phrunner.sh
bash -n scripts/check-runner.sh
# Metadata is optional, CPU availability and Docker access are not.
{
  uname -a
  lscpu
  free -h
  docker version
  docker info --format 'cgroup_version={{.CgroupVersion}} cgroup_driver={{.CgroupDriver}}'
  for f in /sys/fs/cgroup/cpu.max /sys/fs/cgroup/cpu/cpu.cfs_quota_us /sys/fs/cgroup/cpu/cpu.cfs_period_us; do
    if [[ -r "$f" ]]; then printf '%s: ' "$f"; cat "$f"; fi
  done
} > results/runner.txt
test "$(nproc)" -ge 2
for cpu in 0 1; do taskset -c "$cpu" true; done
curl -fsS --max-time 10 --unix-socket /var/run/docker.sock http://localhost/_ping | grep -qx OK
