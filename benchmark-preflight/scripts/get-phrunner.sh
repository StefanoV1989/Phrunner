#!/usr/bin/env bash
set -euo pipefail
mkdir -p results phrunner-bin .cache
# Exact successful published v0.2 source and artifact.
run=47478205906
sha=e0a5ffccdb2294b45921b4a884eb5fbb89495986
artifact=15914562484
gh api "repos/StefanoV1989/Phrunner/actions/runs/$run" | jq -e --arg sha "$sha" '.conclusion=="success" and .head_sha==$sha'
gh api "repos/StefanoV1989/Phrunner/actions/artifacts/$artifact" | jq -e --arg sha "$sha" --argjson run "$run" '.expired==false and .workflow_run.id==$run and .workflow_run.head_sha==$sha'
gh run download "$run" -R StefanoV1989/Phrunner -n phrunner-linux-x86_64 -D .cache/verified-package
(cd .cache/verified-package && sha256sum -c phrunner-linux-x86_64.tar.gz.sha256)
tar -xzf .cache/verified-package/phrunner-linux-x86_64.tar.gz -C phrunner-bin --strip-components=1 phrunner-linux-x86_64/phrunner phrunner-linux-x86_64/php.ini
chmod +x phrunner-bin/phrunner
sha256sum phrunner-bin/phrunner phrunner-bin/php.ini > results/phrunner-sha256.txt
printf '%s\n' "$sha" > results/phrunner-source.txt
