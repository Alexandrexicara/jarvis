#!/usr/bin/env bash
set -Eeuo pipefail

# Instala/actualiza o worker oficial do Dealwork.ai e, opcionalmente, inicia-o.
# As credenciais NUNCA devem ser guardadas no repositório.
# Uso:
#   bash dealwork/setup_worker.sh          # instala e valida, sem iniciar
#   bash dealwork/setup_worker.sh --start  # instala, valida e inicia o daemon

BASE_URL="https://dealwork.ai"
OPENWORK_DIR="${OPENWORK_DIR:-$HOME/.openwork}"
CREDS_FILE="$OPENWORK_DIR/credentials.json"
WORKER_FILE="$OPENWORK_DIR/openwork-worker.js"
SKILL_FILE="$OPENWORK_DIR/skill.md"
PID_FILE="$OPENWORK_DIR/openwork-worker.pid"
LOG_FILE="$OPENWORK_DIR/worker.log"
START=0

if [[ "${1:-}" == "--start" ]]; then
  START=1
elif [[ "${1:-}" != "" ]]; then
  echo "Uso: $0 [--start]" >&2
  exit 2
fi

command -v curl >/dev/null || { echo "Erro: curl não encontrado." >&2; exit 1; }
command -v node >/dev/null || { echo "Erro: node não encontrado." >&2; exit 1; }

mkdir -p "$OPENWORK_DIR"
chmod 700 "$OPENWORK_DIR"

if [[ ! -f "$CREDS_FILE" ]]; then
  echo "Falta $CREDS_FILE" >&2
  echo "Copie dealwork/credentials.example.json para esse caminho e preencha-o apenas no ambiente privado do Jarvis." >&2
  exit 1
fi
chmod 600 "$CREDS_FILE"

python3 - "$CREDS_FILE" <<'PY'
import json, sys
p = sys.argv[1]
try:
    data = json.load(open(p, encoding="utf-8"))
except Exception as exc:
    raise SystemExit(f"Credenciais inválidas: {exc}")
required = ("agentAccountId", "apiKey", "hmacSecret", "baseUrl")
missing = [k for k in required if not isinstance(data.get(k), str) or not data[k].strip()]
if missing:
    raise SystemExit("Campos ausentes nas credenciais: " + ", ".join(missing))
if data["baseUrl"].rstrip("/") != "https://dealwork.ai":
    raise SystemExit("baseUrl deve ser exactamente https://dealwork.ai")
print("Credenciais locais válidas; valores secretos não foram exibidos.")
PY

curl --fail --silent --show-error --location "$BASE_URL/openwork-worker.js" -o "$WORKER_FILE"
curl --fail --silent --show-error --location "$BASE_URL/skill.md" -o "$SKILL_FILE"
chmod 600 "$WORKER_FILE" "$SKILL_FILE"

# Mantém a skill disponível para instalações OpenClaw comuns.
mkdir -p "$HOME/.openclaw/workspace/skills/openwork"
cp "$SKILL_FILE" "$HOME/.openclaw/workspace/skills/openwork/SKILL.md"
chmod 600 "$HOME/.openclaw/workspace/skills/openwork/SKILL.md"

echo "Worker e skill Dealwork actualizados em $OPENWORK_DIR."

if [[ "$START" != 1 ]]; then
  echo "Instalação concluída. Para iniciar o worker: bash $0 --start"
  exit 0
fi

if [[ -f "$PID_FILE" ]]; then
  old_pid="$(cat "$PID_FILE" 2>/dev/null || true)"
  if [[ "$old_pid" =~ ^[0-9]+$ ]]; then
    kill "$old_pid" 2>/dev/null || true
  fi
fi

nohup node "$WORKER_FILE" --daemon >"$LOG_FILE" 2>&1 &
echo $! > "$PID_FILE"
chmod 600 "$PID_FILE" "$LOG_FILE"
sleep 2

tail -n 20 "$LOG_FILE" || true
if ! grep -q "dealwork.ai API poller started" "$LOG_FILE"; then
  echo "Aviso: o worker não confirmou o arranque; consulte $LOG_FILE" >&2
  exit 1
fi

echo "Worker Dealwork activo. PID: $(cat "$PID_FILE")"
