# JARVIS (Phases 1–2)
    ollama pull qwen3.5:2b
    APP_PASSWORD='choose-one' PORT=8000 ./run.sh
Publish that port in Instabox. Needs Python 3.10+, Node 20+, curl.

Architecture: React → FastAPI (serves the built UI and `/api`) → Ollama on 127.0.0.1.

Config: APP_PASSWORD, PORT, OLLAMA_URL, DEFAULT_MODEL, NUM_CTX, FRONTEND_ORIGIN (only if hosting the UI separately), DATABASE_PATH (default `data/jarvis.db` inside the project).

API: GET /api/health, GET /api/models, POST /api/chat (SSE; `conversation_id`, `model`, `content`, `regenerate`), GET/POST /api/conversations, GET/PATCH/DELETE /api/conversations/{id}. All but health need `Authorization: Bearer <password>`.

Troubleshooting: "Ollama is unreachable" → run `ollama serve`. Slow first reply → the model is loading.

Note: plain HTTP sends the password unencrypted; use HTTPS or a tunnel over public networks.

## Persistence
Conversations and messages live in SQLite and survive restarts. Existing data is never overwritten.
User messages are saved before generation; stopped or failed replies keep their partial text.
A hard kill of the server mid-reply loses that reply (not the question). Back up with `sqlite3 data/jarvis.db ".backup backup.db"`.

## Tests
    pip install -r backend/requirements.txt && python3 tests/test_phase2.py
