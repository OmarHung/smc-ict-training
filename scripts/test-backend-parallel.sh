#!/bin/bash
# 後端測試分片並行。每一片用自己的測試資料庫（smc_shardN_test），所以整合測試互不干擾。
# 用法：scripts/test-backend-parallel.sh [輸出目錄]。任何一片失敗就回傳非 0。
set -u
cd "$(dirname "$0")/../backend" || exit 1
OUT="${1:-$(mktemp -d)}"
mkdir -p "$OUT"
export MLFLOW_DISABLE_AGENT_HINT=1
if [ "$(uname -s)" = Darwin ]; then
  export DYLD_FALLBACK_LIBRARY_PATH="$(echo "$PWD"/.venv/lib/python*/site-packages/sklearn/.dylibs)"
fi
export OMP_NUM_THREADS="${OMP_NUM_THREADS:-2}"

SHARDS="${SHARDS:-6}"
pids=()
for ((i = 0; i < SHARDS; i++)); do
  # 由大到小輪流分配測試檔，讓每一片的份量接近
  files=$(find tests -name 'test_*.py' -print0 | xargs -0 wc -l | grep -v ' total$' | sort -rn |
    awk -v n="$SHARDS" -v k="$i" '(NR - 1) % n == k {print $2}')
  # shellcheck disable=SC2086
  POSTGRES_DB="smc_shard${i}_test" COVERAGE_FILE="$OUT/.coverage.$i" \
    .venv/bin/python -m pytest -q -p no:cacheprovider --cov=app --cov-report= $files \
    >"$OUT/shard$i.txt" 2>&1 &
  pids+=($!)
done

status=0
for i in "${!pids[@]}"; do
  wait "${pids[$i]}" || status=1
  echo "shard$i: $(tail -1 "$OUT/shard$i.txt")"
done
grep -hE '^(FAILED|ERROR|SKIPPED)' "$OUT"/shard*.txt
(cd "$OUT" && "$OLDPWD/.venv/bin/python" -m coverage combine -q .coverage.* 2>/dev/null)
COVERAGE_FILE="$OUT/.coverage" .venv/bin/python -m coverage report 2>/dev/null | tail -1
echo "輸出：$OUT"
exit $status
