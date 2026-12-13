# Running the hub

Commands run from the repository folder. On Windows use PowerShell; the `docker compose`
commands are the same on every platform.

## Upgrading

```bash
git pull
docker compose up -d --build
```

The hub migrates the database on start (Alembic) and keeps existing data. A database created
by the proof-of-concept build is detected and brought under migrations automatically.

### Upgrading from the proof of concept

The production release needs three values the proof of concept didn't. Add them to `.env`
before `docker compose up -d --build` (or compare with `.env.example`):

- `HUB_PASSWORD`: the first administrator's password (user `HUB_USERNAME`). Other users are
  added in the hub under Administration → Users.
- `GRAFANA_ADMIN_PASSWORD`: now required. Grafana only applies it when its volume is first
  created; an existing Grafana keeps its current admin password.
- `WEBHOOK_TOKEN`: if it is still `change-me`, change it and update the webhook URL in UniFi.

## Status and logs

```bash
docker compose ps                 # all services should be "running", the hub "healthy"
docker compose logs -f hub        # live hub log
```

Logs rotate automatically (5 × 10 MB per container).

## Backups

What to keep: the database and your `.env` (it holds `HUB_SECRET_KEY`, without which saved
UniFi API keys cannot be decrypted).

Back up the database to a file:

```bash
docker compose exec -T postgres pg_dump -U hub -d hub -Fc > hub-backup.dump
```

Restore it into a running stack (replaces current data):

```bash
docker compose stop hub
docker compose exec -T postgres pg_restore -U hub -d hub --clean --if-exists < hub-backup.dump
docker compose start hub
```

Use your `POSTGRES_USER` / `POSTGRES_DB` values if you changed them. On Windows, run these in
PowerShell 7 or `cmd`; Windows PowerShell 5.1 rewrites binary output, so use
`docker compose exec -T postgres pg_dump -U hub -d hub -Fc -f /tmp/hub.dump` followed by
`docker compose cp postgres:/tmp/hub.dump hub-backup.dump` there instead.

## Data retention

Site health snapshots and ISP samples older than `RETENTION_DAYS` (default 365) are removed
every six hours. Alarms, comments, cases and AI runs are never removed automatically.

## Exposing the hub

UniFi consoles must reach the webhook URL. On a local network that is
`http://<hub-ip>:8000/api/webhooks/unifi/<WEBHOOK_TOKEN>`. To reach the hub from outside, put
it behind a reverse proxy with HTTPS (Caddy, Traefik, nginx, or a Cloudflare Tunnel) rather
than forwarding port 8000 directly. Sign-in cookies are marked secure when the hub sees the
request as HTTPS: add `FORWARDED_ALLOW_IPS=<proxy address>` to `.env` so it trusts the proxy's
`X-Forwarded-Proto` header.

## Troubleshooting

- **Hub can't connect to the database on first start**: check `docker compose logs postgres`.
  If the first start failed (for example the init script had Windows line endings from an
  older clone), the database volume is half-initialised. Pull the latest code, then reset it:
  `docker compose down -v && docker compose up -d --build` (this deletes stored hub data).
- **Changed `POSTGRES_PASSWORD` after the first start**: the volume keeps the old password.
  Restore it, or reset the volume as above.
- **`required variable ... is missing a value`**: a required value is not set in `.env`. Compare
  it with `.env.example`.
- **Forgotten password**: another administrator can set a new one under Administration → Users.
  If the only administrator is locked out, reset their password from the server:
  `docker compose exec hub python -c "from app.db import SessionLocal; from app.models import User; from app.auth import hash_password; s=SessionLocal(); u=s.query(User).filter_by(username='admin').one(); u.password_hash=hash_password('NEW-PASSWORD'); s.commit()"`
- **Too many failed sign-ins**: after 10 failures from one address in ten minutes, sign-in is
  paused for that address for ten minutes.
- **Saved UniFi accounts fail with a decryption error**: `HUB_SECRET_KEY` changed. Restore the
  old value, or delete and re-add the accounts under Setup.
