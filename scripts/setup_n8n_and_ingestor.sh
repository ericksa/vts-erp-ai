#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

# ---- .env (idempotent) ----
ENV="$ROOT/.env"
touch "$ENV"
add_if_missing () {
  KEY="$1"; VAL="$2"
  grep -qE "^${KEY}=" "$ENV" || echo "${KEY}=${VAL}" >> "$ENV"
}

# n8n secrets / config
add_if_missing N8N_BASIC_AUTH_USER "admin"
add_if_missing N8N_BASIC_AUTH_PASSWORD "ChangeMe_Adm1n!"
add_if_missing N8N_HOST "localhost"
add_if_missing N8N_PORT "5678"
add_if_missing N8N_PROTOCOL "http"
add_if_missing GENERIC_TIMEZONE "America/Detroit"

# DB for n8n
add_if_missing N8N_DB_USER "n8n"
add_if_missing N8N_DB_PASSWORD "n8n_pass"
add_if_missing N8N_DB_NAME "n8n"
add_if_missing N8N_DB_HOST "n8n-db"
add_if_missing N8N_DB_PORT "5432"

# ERPNext API (fill these)
add_if_missing ERP_BASE_URL "http://localhost:8080"
add_if_missing ERP_API_KEY "set_me"
add_if_missing ERP_API_SECRET "set_me"

# SAM.gov (fill these)
add_if_missing SAM_SEARCH_URL "https://api.sam.gov/prod/opportunities/v2/search"
add_if_missing SAM_API_KEY "set_me"
add_if_missing SAM_NAICS "54151*"
add_if_missing SAM_POLL_SECONDS "600"

# Generate encryption key once
if ! grep -q "^N8N_ENCRYPTION_KEY=" "$ENV"; then
  echo "N8N_ENCRYPTION_KEY=$(openssl rand -hex 32)" >> "$ENV"
fi

# ---- docker-compose for n8n + ingestor ----
cat > "$ROOT/docker-compose.n8n.yml" <<'YML'
version: "3.9"
name: vts-erp-ai
services:
  n8n-db:
    image: postgres:16-alpine
    container_name: vts-n8n-db
    environment:
      POSTGRES_USER: ${N8N_DB_USER}
      POSTGRES_PASSWORD: ${N8N_DB_PASSWORD}
      POSTGRES_DB: ${N8N_DB_NAME}
    volumes:
      - ./n8n/db:/var/lib/postgresql/data
    networks:
          - vts_erp_ai_net
          - erpnext_net
    restart: unless-stopped

  n8n:
    image: n8nio/n8n:latest
    container_name: vts-n8n
    depends_on: [n8n-db]
    environment:
      DB_TYPE: postgresdb
      DB_POSTGRESDB_HOST: ${N8N_DB_HOST}
      DB_POSTGRESDB_PORT: ${N8N_DB_PORT}
      DB_POSTGRESDB_DATABASE: ${N8N_DB_NAME}
      DB_POSTGRESDB_USER: ${N8N_DB_USER}
      DB_POSTGRESDB_PASSWORD: ${N8N_DB_PASSWORD}
      N8N_BASIC_AUTH_ACTIVE: "true"
      N8N_BASIC_AUTH_USER: ${N8N_BASIC_AUTH_USER}
      N8N_BASIC_AUTH_PASSWORD: ${N8N_BASIC_AUTH_PASSWORD}
      N8N_ENCRYPTION_KEY: ${N8N_ENCRYPTION_KEY}
      N8N_HOST: ${N8N_HOST}
      N8N_PORT: ${N8N_PORT}
      N8N_PROTOCOL: ${N8N_PROTOCOL}
      WEBHOOK_URL: ${N8N_PROTOCOL}://${N8N_HOST}:${N8N_PORT}/
      GENERIC_TIMEZONE: ${GENERIC_TIMEZONE}
    ports:
      - "${N8N_PORT}:5678"
    volumes:
      - ./n8n/data:/home/node/.n8n
    networks:
      - vts_erp_ai_net
      - erpnext_net
    restart: unless-stopped

  sam-gov-ingestor:
    image: python:3.11-slim
    container_name: vts-sam-ingestor
    working_dir: /app
    command: ["python","-u","main.py"]
#    environment:
#      SAM_SEARCH_URL: ${SAM_SEARCH_URL}
#      SAM_API_KEY: ${SAM_API_KEY}
#      SAM_NAICS: ${SAM_NAICS}
#      SAM_POLL_SECONDS: ${SAM_POLL_SECONDS}
#      ERP_BASE_URL: ${ERP_BASE_URL}
#      ERP_API_KEY: ${ERP_API_KEY}
#      ERP_API_SECRET: ${ERP_API_SECRET}
#      TZ: ${GENERIC_TIMEZONE}
    volumes:
      - ./sam-gov-ingestor:/app
    env_file:
      - /Users/adamerickson/.config/vts/secrets.env
    depends_on:
      - vts-n8n
    networks:
      - vts_erp_ai_net
      - erpnext_net
    restart: unless-stopped

networks:
  vts-net:
    name: vts-net
YML

# ---- ingestor code ----
cat > "$ROOT/sam-gov-ingestor/requirements.txt" <<'REQ'
requests
tenacity
python-dateutil
pydantic
REQ

cat > "$ROOT/sam-gov-ingestor/main.py" <<'PY'
import os, time, json, sys
from urllib.parse import urlencode
import requests
from tenacity import retry, wait_fixed, stop_after_attempt

SAM_URL = os.environ.get("SAM_SEARCH_URL", "").rstrip("/")
API_KEY = os.environ.get("SAM_API_KEY", "")
NAICS = os.environ.get("SAM_NAICS", "54151*")
POLL = int(os.environ.get("SAM_POLL_SECONDS", "600"))
ERP_BASE = os.environ.get("ERP_BASE_URL", "").rstrip("/")
ERP_KEY = os.environ.get("ERP_API_KEY", "")
ERP_SECRET = os.environ.get("ERP_API_SECRET", "")

def log(*a): print(*a, flush=True)

@retry(wait=wait_fixed(5), stop=stop_after_attempt(5))
def get_sam_page(page=0):
    if not SAM_URL or not API_KEY:
        raise RuntimeError("SAM_SEARCH_URL or SAM_API_KEY is missing")
    params = {
        "api_key": API_KEY,
        "naics": NAICS,
        "page": page,
        "limit": 25,
        # add more filters as needed, e.g. postedFrom/postedTo
    }
    url = f"{SAM_URL}?{urlencode(params)}"
    r = requests.get(url, timeout=30)
    r.raise_for_status()
    return r.json()

def upsert_into_erp(opportunity):
    if not ERP_BASE or not ERP_KEY or not ERP_SECRET:
        log("ERP creds missing; skipping ERP insert")
        return
    # Example ERPNext REST call (adjust doctype/fields for your schema)
    # Create an Issue or Opportunity with relevant fields
    payload = {
        "doctype": "Issue",
        "subject": opportunity.get("title") or "SAM Opportunity",
        "description": json.dumps(opportunity)[:2000],
    }
    headers = {"Authorization": f"token {ERP_KEY}:{ERP_SECRET}"}
    url = f"{ERP_BASE}/api/resource/Issue"
    r = requests.post(url, json=payload, headers=headers, timeout=30)
    if r.status_code not in (200, 201):
        log("ERP insert failed:", r.status_code, r.text)
    else:
        log("ERP insert ok:", payload["subject"])

def main():
    log("Starting SAM.gov ingestor…")
    seen = set()
    while True:
        try:
            data = get_sam_page(0)
            items = data.get("opportunitiesData", []) or data.get("data", []) or []
            log(f"Fetched {len(items)} items")
            for it in items:
                uid = it.get("noticeId") or it.get("id") or it.get("solicitationNumber")
                if not uid or uid in seen: 
                    continue
                seen.add(uid)
                upsert_into_erp(it)
        except Exception as e:
            log("Loop error:", e)
        time.sleep(POLL)

if __name__ == "__main__":
    main()
PY

echo "Done. To start: docker compose -f docker-compose.n8n.yml up -d"
