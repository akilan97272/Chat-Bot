# JARVIS
A self-hosted, multi-user AI assistant that runs local models through Ollama.

## Features
Streaming chat with stored conversations; accounts with admin and user roles; per-user assistant names and timezones;
session management and audit logging; editable long-term memory with automatic extraction and semantic recall;
a knowledge graph (API only); IST/UTC clock.

## Screenshots
_To be added._ ![Sign-in](docs/screenshots/sign-in.png) ![Chat](docs/screenshots/chat.png) ![Settings](docs/screenshots/settings.png)

## Stack and architecture
React, TypeScript, Vite, Tailwind CSS · FastAPI, SQLAlchemy, SQLite · Ollama · Docker Compose

    Browser -> JARVIS (FastAPI: UI + /api) -> Ollama (private Docker network)
                        `-> SQLite

## Layout
    backend/app/   API (auth, admin, conversations, memory, graph)
    frontend/src/  React UI
    scripts/       storage setup and migration
    tests/         backend and browser checks

## Prerequisites
Docker with Compose. For local development: Python 3.10+, Node 20+, Ollama.

## Configuration
Copy `.env.example` to `.env`.

| Variable | Purpose |
|---|---|
| APP_PASSWORD | One-time code for creating the first admin |
| REGISTRATION | `closed` (default) or `open` |
| COOKIE_SECURE, COOKIE_SAMESITE, SESSION_MAX_AGE | Session cookie |
| RATE_LIMIT_ATTEMPTS, RATE_LIMIT_WINDOW | Attempts per window (seconds) |
| DEFAULT_MODEL, EMBED_MODEL, NUM_CTX | Models and context size |
| MEMORY_MIN_SCORE | Similarity threshold for recall |
| OLLAMA_DATA, JARVIS_DATA, JARVIS_LOGS, PORT | Docker host paths and port |
| OLLAMA_URL, DATABASE_PATH, LOG_DIR, FRONTEND_ORIGIN | Set by Compose or for custom setups |

## Local development
    python3 -m venv .venv && .venv/bin/pip install -r backend/requirements.txt
    APP_PASSWORD=<setup-code> COOKIE_SECURE=false .venv/bin/uvicorn app.main:app --app-dir backend --reload
    cd frontend && npm install && npm run dev

## Docker
`docker compose up -d --build` starts `jarvis` (published on PORT) and `ollama` (bound to 127.0.0.1 on the host).

## Persistent data
    /srv/jarvis/data/          jarvis.db and backups/
    /srv/jarvis/logs/          application logs
    /srv/ollama/models/        models

## Ollama
    docker compose exec ollama ollama pull qwen3.5:2b
    docker compose exec ollama ollama pull nomic-embed-text

## Data and memory
SQLite holds users, sessions, conversations, messages, memories (with embeddings), entities, relationships and audit logs.
Recall and automatic extraction are per-user settings, on by default. Low-confidence memories are not used until confirmed.
Commands: "remember that …", "forget this", "update memory #3: …", "what do you remember about me", "don't remember this".

## Authentication
The first account is the administrator and needs the setup code. Passwords use Argon2id; sessions use HttpOnly cookies
with CSRF tokens. Reset a password: `docker compose exec jarvis python -m app.reset <username>`.

## API
| Area | Routes under /api |
|---|---|
| Auth | GET auth/status, auth/me, auth/sessions; PATCH auth/me; POST auth/register, login, logout, change-password; DELETE auth/sessions/{id\|others} |
| Chat | GET models; POST chat (SSE); GET/POST conversations; GET/PATCH/DELETE conversations/{id} |
| Memory | GET/POST memories; POST memories/reindex; PATCH/DELETE memories/{id} |
| Graph | GET graph; POST graph/entities, graph/relationships; PATCH graph/relationships/{id}; DELETE either |
| Admin | GET/POST admin/users; PATCH/DELETE admin/users/{id}; POST admin/users/{id}/reset-password; GET admin/audit-logs, admin/sessions |

## Health
`/api/health/live` (process running) and `/api/health/ready` (database and Ollama; 503 if either fails).

## Web access
Off by default (`WEB_ACCESS=true` enables it). Providers: SearXNG, Brave Search, Tavily, tried in SEARCH_PROVIDERS order.
Links you send are read whenever WEB_ACCESS is on. With Web search on, every message is searched (URLs are removed from the query). Research writes up to
3 queries, reads up to RESEARCH_PAGES pages and cites them. API: GET web/status, web/history; DELETE web/history/{id}.

Privacy and safety: your message is sent to the search provider. Only public addresses on ports 80/443 are fetched,
re-checked on each redirect and pinned to the checked IP. Page text is treated as untrusted, memories are left out of
web-grounded prompts, and images in replies are not rendered. These reduce prompt injection; they cannot eliminate it.
History keeps queries and links (not page text), 100 entries, 30 days, pruned on the next search.

## Testing
    python3 tests/test_phase31.py                 # backend
    cd frontend && npm run build && cd ..
    python3 tests/test_web.py
    python3 tests/test_ui.py                      # needs playwright with Chromium

## Backups
Back up the database with SQLite's backup API, not by copying a live file.

## Security
Serve over HTTPS, keep `.env` private and do not expose Ollama.

## Troubleshooting
Sign-in does not stick: a Secure cookie is being used over plain HTTP. No replies: check `/api/health/ready`.

## Roadmap
Knowledge graph screen, automatic graph extraction, admin pagination and in-app admin dialogs, invitation codes, voice.

3.4.1: trusted research rules live in the system prompt; page text is delimited as untrusted data.
History records each query actually sent, including failed ones (provider `failed`).
