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

## 3.1: accounts and Docker (replaces the password-header auth described earlier)
Deploy:

    cp .env.example .env        # set APP_PASSWORD
    cp -r data data.manual-backup   # with the old server stopped
    docker rm -f ollama         # only if an ollama container already exists; models stay on disk
    docker compose up -d --build

Open the port and create the admin account, using APP_PASSWORD as the setup code. Phase 2 conversations are assigned to it.
The first start also writes `data/jarvis.pre-3.2-<time>.db`.

Rollback: `docker compose stop jarvis`, move `data/jarvis.db*` aside, copy the pre-3.1 file to `data/jarvis.db`, run the Phase 2 code.

API: GET /api/auth/status, POST /api/auth/register|login|logout|change-password, GET/PATCH /api/auth/me.
Cookie sessions; writes need `X-CSRF-Token`; login and register need `X-Requested-With: jarvis`.

Set REGISTRATION=open to let others sign up (recreate the container afterwards). Reset a password:
`docker compose exec jarvis python -m app.reset <username>`. Set COOKIE_SECURE=true behind HTTPS.

Tests: `python3 tests/test_phase31.py`

## 3.2: admin, sessions, hardening (supersedes the 3.1 deploy steps)
**Before touching the old Ollama container**, find where its models really are:

    docker inspect ollama --format '{{range .Mounts}}{{.Type}} {{.Source}} -> {{.Destination}}{{println}}{{end}}'

Put the Source path mounted at /root/.ollama into `OLLAMA_DATA` in `.env` (works for bind mounts and volumes).
Never run `docker volume prune` or `docker compose down -v`. Then:

    docker compose stop jarvis
    cp -r data data.backup-3.1
    sudo chown -R 10001:10001 data     # the app no longer runs as root
    docker stop ollama && docker rename ollama ollama-old   # only if it was not created by this Compose file
    docker compose up -d --build

Cookies are Secure by default: serve over HTTPS, or set COOKIE_SECURE=false on a trusted network.
Behind a proxy, set uvicorn's FORWARDED_ALLOW_IPS to the proxy address only, or all users share one rate limit.
Roles: admin and user; admin APIs never return conversations. Deleting an account permanently removes its
conversations, messages and sessions. No email recovery: an admin resets passwords.
Time is stored in UTC and shown in each user's timezone (default Asia/Kolkata).

API: GET/DELETE /api/auth/sessions[/{id}|/others]; GET/POST /api/admin/users; PATCH/DELETE /api/admin/users/{id};
POST /api/admin/users/{id}/reset-password; GET /api/admin/audit-logs; GET /api/admin/sessions.

Rollback: stop jarvis, move `data/jarvis.db*` aside, restore the `pre-3.2` backup as `data/jarvis.db`, run the 3.1 code.
Troubleshooting: login loops back to the sign-in page -> Secure cookie over HTTP.

## 3.3: /srv storage and memory (supersedes earlier storage and deploy steps)
    docker compose stop                       # and stop any other ollama/jarvis container
    sudo scripts/migrate_to_srv.sh ./data <old OLLAMA_DATA path>
    # in .env: OLLAMA_DATA=/srv/ollama JARVIS_DATA=/srv/jarvis/data JARVIS_LOGS=/srv/jarvis/logs
    docker compose config && docker compose up -d --build
    docker compose exec ollama ollama list    # existing models should appear
    docker compose exec ollama ollama pull nomic-embed-text

Rollback: `docker compose down` (never `-v`), restore the previous `.env` and code. The originals were not changed,
but anything written after the migration exists only in /srv.
Backup: `sudo sqlite3 /srv/jarvis/data/jarvis.db ".backup /srv/jarvis/data/backups/manual.db"`.
Restore: stop jarvis, move `jarvis.db*` aside, copy the backup to `jarvis.db`, `chown 10001:10001` it.
Check space and permissions: `du -sh /srv/*/*; ls -ln /srv/jarvis /srv/ollama`.

Memory: say "remember that ..." or use Settings > Memory. Relevant entries are matched by embedding
(EMBED_MODEL, MEMORY_MIN_SCORE). Exact duplicates are skipped; conflicting entries are both kept for you to edit.
API: GET/POST /api/memories, PATCH/DELETE /api/memories/{id}; GET /api/health/live and /ready.

## 3.3.1
Fresh install: `sudo scripts/init_srv.sh`. Upgrade from 3.3: `docker compose up -d --build` (a backup is written first).
Memory: automatic extraction and use in replies are both ON by default, per user (Memory screen).
Extraction uses the chat model after each reply. Confidence: your "remember" 0.95, stated outright 0.85,
inferred, hedged or contradicting 0.5. Below 0.7 is not used until you confirm it.
Commands: "remember this", "remember that ...", "forget this", "forget #3", "forget about ...",
"update memory #3: ...", "what do you remember about me", "don't remember this".
API: POST /api/memories/reindex; GET /api/graph; POST /api/graph/entities and /relationships;
PATCH /api/graph/relationships/{id}; DELETE either. Both graph tables are created automatically.
Rollback: restore `backups/jarvis.pre-3.3.1-<time>.db` and run the 3.3 code.
