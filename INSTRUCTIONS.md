# Operations
Run from the project directory.

## Environment
`cp .env.example .env && chmod 600 .env`, then set APP_PASSWORD, OLLAMA_DATA=/srv/ollama,
JARVIS_DATA=/srv/jarvis/data, JARVIS_LOGS=/srv/jarvis/logs. Plain HTTP on a trusted network only: COOKIE_SECURE=false.

## First deployment
    sudo scripts/init_srv.sh          # fresh install
    docker compose config
    docker compose up -d --build      # the database is created on first start
    docker compose exec ollama ollama pull qwen3.5:2b
    docker compose exec ollama ollama pull nomic-embed-text
    docker compose ps && curl -f http://127.0.0.1:8000/api/health/ready
Existing data: stop the containers, then `sudo scripts/migrate_to_srv.sh <old data dir> <old ollama dir>` instead of init_srv.sh.
Find the old Ollama path first: `docker inspect ollama --format '{{range .Mounts}}{{.Source}} -> {{.Destination}} {{end}}'`

## Update
    docker image tag jarvis:3.1 jarvis:previous     # keep the running image
    cp -r . ../jarvis-previous-release
    # back up (below), replace the code, keep .env
    docker compose build jarvis && docker compose up -d
Restart: `docker compose restart`. Never use `down -v` or `docker volume prune`.

## Backup
    sudo python3 - <<'PY'
    import sqlite3, time
    src = sqlite3.connect("/srv/jarvis/data/jarvis.db")
    dst = sqlite3.connect(f"/srv/jarvis/data/backups/manual-{int(time.time())}.db")
    src.backup(dst)
    print(dst.execute("pragma integrity_check").fetchone()[0])   # must print ok
    PY
Copy backups off the server. Models can be re-downloaded; to back them up: `sudo tar -C /srv -czf ollama.tgz ollama`.

## Restore
    docker compose stop jarvis
    sudo mkdir /srv/jarvis/data/replaced && sudo mv /srv/jarvis/data/jarvis.db* /srv/jarvis/data/replaced/
    sudo cp /srv/jarvis/data/backups/<file>.db /srv/jarvis/data/jarvis.db
    sudo chown 10001:10001 /srv/jarvis/data/jarvis.db && docker compose up -d

## Rollback
1. `docker compose stop jarvis`
2. Run a backup (above) and keep it. Note the current release folder.
3. Previous image: `docker image ls jarvis`; previous code: `../jarvis-previous-release`.
4. Application rollback (try this first; added columns and tables normally stay compatible):
   `docker image tag jarvis:previous jarvis:3.1 && docker compose up -d --no-build`
5. Database rollback only if the old version cannot run on the current database: follow Restore with the
   `jarvis.pre-<version>-*.db` backup. Everything written since that backup is lost from the app; it remains in `replaced/`.
6. Restore Ollama data only if model files are damaged.
7. Releases before 3.2 run as root and use older paths; use that release's own Compose file and `.env`.
8. Verify: `curl -f http://127.0.0.1:8000/api/health/ready`, sign in, open an old conversation.

## Logs and status
    docker compose ps
    docker compose logs --tail=100 jarvis ollama
    sudo tail -n 100 /srv/jarvis/logs/jarvis.log

## Troubleshooting
- Permission denied / cannot open database: `sudo chown -R 10001:10001 /srv/jarvis/data /srv/jarvis/logs`
- Ollama unavailable: `docker compose logs ollama`; `docker compose restart ollama`
- Missing variable: `docker compose config` names it; add it to `.env`
- Container will not start: check logs, and that the `ollama` container name and PORT are not already in use
- Health check fails: compare `/api/health/live` with `/api/health/ready`
- Model not found: `docker compose exec ollama ollama list`, then pull it

## Security
Keep `.env` and backups readable only by you. Ollama stays on 127.0.0.1 and the private network.
The app runs as UID 10001. Use HTTPS outside a trusted network.

## Web access
- SearXNG: set in `.env` WEB_ACCESS=true, SEARCH_PROVIDERS=searxng, SEARXNG_SECRET=$(openssl rand -hex 32) (paste the value),
  then `docker compose --profile search up -d --build`. No ports are published.
- Brave or Tavily: set SEARCH_PROVIDERS=brave (or tavily, or a list) and the matching API key, then `docker compose up -d`.
- Disable: WEB_ACCESS=false, `docker compose up -d`, `docker compose --profile search stop searxng`.
- Troubleshooting: `docker compose logs searxng jarvis`. A 403 from SearXNG means `json` is missing from search.formats.
- Rollback: follow Rollback above. This release adds `messages.sources` and `search_history`; a backup
  `jarvis.pre-3.4-<time>.db` is written first. The 3.3 code can run on the upgraded database.

## Upgrading to 3.4.1
No schema changes. Back up, replace the code, run `docker compose config -q`, then `docker compose up -d --build`.
