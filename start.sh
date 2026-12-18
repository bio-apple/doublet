#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p "$HOME/.streamlit"
if [[ ! -f "$HOME/.streamlit/credentials.toml" ]]; then
  printf '[general]\nemail = ""\n' >"$HOME/.streamlit/credentials.toml"
fi
export TOKENIZERS_PARALLELISM=false
export PYTORCH_ENABLE_MPS_FALLBACK=1

import_check='import streamlit, chromadb, sentence_transformers, mineru.utils.pdf_text_tool, pypdfium2'

pick_python() {
  local candidate resolved seen=" "
  local -a candidates=()
  if [[ -n "${PYTHON:-}" ]]; then
    candidates+=("$PYTHON")
  fi
  candidates+=(python3 python3.13 python3.12 python3.11 python3.10)
  for candidate in "${candidates[@]}"; do
    if [[ "$candidate" == /* ]]; then
      resolved="$candidate"
      [[ -x "$resolved" ]] || continue
    else
      resolved="$(command -v "$candidate" 2>/dev/null || true)"
      [[ -n "$resolved" ]] || continue
    fi
    case "$seen" in
      *" $resolved "*) continue ;;
    esac
    seen+="$resolved "
    if "$resolved" -c "$import_check" >/dev/null 2>&1; then
      printf '%s\n' "$resolved"
      return 0
    fi
  done
  return 1
}

if ! PY="$(pick_python)"; then
  echo "当前 python3 无法导入 mineru。" >&2
  echo "requirements.txt 固定 mineru==3.4.5，只支持 Python 3.10–3.13。conda base 的 Python 3.14 装不上这个版本。" >&2
  echo "请改用 Python 3.12 安装依赖后重试：python3.12 -m pip install -r requirements.txt" >&2
  exit 1
fi

current="$(command -v python3 || true)"
if [[ -n "$current" && "$PY" != "$current" ]]; then
  echo "当前 python3 无法导入 mineru，改用 $PY" >&2
fi

if ! command -v ocrmypdf >/dev/null 2>&1; then
  echo "未找到 ocrmypdf。文字层不足的 PDF 需要这个命令。" >&2
  echo "请先安装：brew install ocrmypdf" >&2
  exit 1
fi

CERT="$("$PY" -c 'import certifi; print(certifi.where())')"
export SSL_CERT_FILE="$CERT"
export REQUESTS_CA_BUNDLE="$CERT"
export CURL_CA_BUNDLE="$CERT"
export PYTHONPATH="${PWD}${PYTHONPATH:+:${PYTHONPATH}}"
if [[ "$(uname -s)" == Darwin ]]; then
  (sleep 2 && open "http://127.0.0.1:8501") &
fi
exec "$PY" -m streamlit run app.py
