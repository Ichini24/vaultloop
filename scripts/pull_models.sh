#!/usr/bin/env bash
# Pull the local models into the running ollama container.
# Run after `docker compose up -d ollama`.
set -euo pipefail

GEMMA_MODEL="${GEMMA_MODEL:-gemma2:9b-instruct-q4_K_M}"
EMBED_MODEL="${EMBED_MODEL:-nomic-embed-text}"

echo "Pulling ${GEMMA_MODEL} (planner, ~5.5GB) ..."
docker compose exec ollama ollama pull "${GEMMA_MODEL}"

echo "Pulling ${EMBED_MODEL} (embeddings, <1GB) ..."
docker compose exec ollama ollama pull "${EMBED_MODEL}"

echo "Done. Loaded models:"
docker compose exec ollama ollama list
