#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

check() {
  local label=$1 expected=$2 actual
  shift 2
  actual=$(python3 export.py "$@")
  if [[ "$actual" != "$expected" ]]; then
    printf 'FAIL %s\n' "$label" >&2
    exit 1
  fi
  printf 'PASS %s\n' "$label"
}

check 'BHV-1: 一覧の順で選択した本を出力する' $'海\n月' 3 1
check 'BHV-2: 個人用メモを含めない' '海' 1
