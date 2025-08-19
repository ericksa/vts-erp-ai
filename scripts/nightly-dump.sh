#!/usr/bin/env bash
set -euo pipefail
VTS=$(date -u +"%Y%m%d-%H%M%S")
mkdir -p backup/VTS

#docker exec -i $(docker ps -qf name=postgres) pg_dump -U postgres -Fc vectordb > backup/VTS/vectordb.dump
#docker exec -i $(docker ps -qf name=ollama) ollama list > backup/VTS/ollama_models.txt

cp .env backup/VTS/.env.sample
tar -czf backup/VTS.tgz -C backup $TS && rm -rf backup/VTS
