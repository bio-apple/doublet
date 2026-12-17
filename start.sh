#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p "$HOME/.streamlit"
if [[ ! -f "$HOME/.streamlit/credentials.toml" ]]; then
  printf '[general]\nemail = ""\n' >"$HOME/.streamlit/credentials.toml"
fi
export TOKENIZERS_PARALLELISM=false
export PYTORCH_ENABLE_MPS_FALLBACK=1
CERT="$(python3 -c 'import certifi; print(certifi.where())')"
export SSL_CERT_FILE="$CERT"
export REQUESTS_CA_BUNDLE="$CERT"
export CURL_CA_BUNDLE="$CERT"
export PYTHONPATH="${PWD}${PYTHONPATH:+:${PYTHONPATH}}"
python3 -c "import streamlit, chromadb, sentence_transformers, mineru.utils.pdf_text_tool, pypdfium2" \
  || { echo "请先运行：python3 -m pip install -r requirements.txt" >&2; exit 1; }
if [[ "$(uname -s)" == Darwin ]]; then
  (sleep 2 && open "http://127.0.0.1:8501") &
fi
exec python3 -m streamlit run app.py
