#!/usr/bin/env bash
set -euo pipefail
mkdir -p results phrunner-bin .cache
# Exact successful v0.3 candidate source and artifact.
run=47487105802
sha=fd32fc085ab57f391f1bf97ad3d71b0acfccae58
artifact=15918942238
gh api "repos/StefanoV1989/Phrunner/actions/runs/$run" | jq -e --arg sha "$sha" '.conclusion=="success" and .head_sha==$sha'
gh api "repos/StefanoV1989/Phrunner/actions/artifacts/$artifact" | jq -e --arg sha "$sha" --argjson run "$run" '.expired==false and .workflow_run.id==$run and .workflow_run.head_sha==$sha'
gh run download "$run" -R StefanoV1989/Phrunner -n phrunner-linux-x86_64 -D .cache/verified-package
(cd .cache/verified-package && sha256sum -c phrunner-linux-x86_64.tar.gz.sha256)
tar -xzf .cache/verified-package/phrunner-linux-x86_64.tar.gz -C phrunner-bin --strip-components=1 phrunner-linux-x86_64/phrunner phrunner-linux-x86_64/php.ini
chmod +x phrunner-bin/phrunner
sha256sum phrunner-bin/phrunner phrunner-bin/php.ini > results/phrunner-sha256.txt
printf '%s\n' "$sha" > results/phrunner-source.txt
