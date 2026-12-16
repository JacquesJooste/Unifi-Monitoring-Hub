# UniFi Monitoring Hub

A self-hosted, AI-assisted monitoring hub for UniFi deployments, from a single
console to multi-site estates. It combines:

- **UniFi alarm webhooks**: received, mapped to clean columns and stored, with a live alarm feed.
- **UniFi Site Manager API**: give it an API key and it discovers your consoles and sites; tick the sites to monitor and it polls their health, devices and ISP quality.
- **AI agents**: Claude, OpenAI or a local Ollama model, with tools over the hub's data. A built-in "Site summariser" agent reviews a site over any time window and recommends actions.
- **Monitor**: one screen that ranks what needs attention across every site, most urgent first.
- **Dashboards**: build your own in the hub (drag-and-drop grid, charts, calculated widgets) or start from the templates. Grafana is included for ad-hoc exploration.

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for the design and stack, and
[docs/OPERATIONS.md](docs/OPERATIONS.md) for upgrades, backups and troubleshooting.

## Install (self-hosted)

Needs Docker Desktop (Windows, macOS) or Docker Engine with the Compose plugin (Linux).

```bash
git clone https://github.com/JacquesJooste/Unifi-Monitoring-Hub.git
cd Unifi-Monitoring-Hub
# Create .env with random secrets (or copy .env.example to .env and edit it):
powershell -ExecutionPolicy Bypass -File scripts\new-env.ps1   # Windows
sh scripts/new-env.sh                                           # Linux, macOS
docker compose up -d --build
```

- Hub: http://localhost:8000. Sign in as `HUB_USERNAME` (default `admin`) with `HUB_PASSWORD` from `.env`;
  that account is the first administrator. With `HUB_PASSWORD` empty, the hub asks you to create
  the administrator the first time you open it.
- Grafana (optional, for ad-hoc exploration): http://localhost:3000, user `admin`, password `GRAFANA_ADMIN_PASSWORD`.
- API docs: http://localhost:8000/docs.
- Optional local LLM: `docker compose --profile ollama up -d`, then `docker compose exec ollama ollama pull qwen3`.

All containers restart automatically with Docker (`restart: unless-stopped`), so the hub comes back
after a reboot as long as Docker starts with the machine. The database schema is migrated
automatically on start; data lives in the `pgdata` Docker volume.

To use the AI assistant, add an Anthropic or OpenAI key (or an Ollama address) under
**Administration → Settings**. It takes effect straight away.

### First run

1. **Administration → Users**: add the people who will use the hub and give each a role.
2. **Setup** → paste a UniFi Site Manager API key (from unifi.ui.com → API). Preview or save; the hub discovers consoles and sites.
   The hub starts with no accounts or sites; sites are named after their UniFi console.
3. Tick the sites to monitor. They are polled at the interval set under Administration (or click **Sync now**).
4. In UniFi, add an alarm with a **Webhook** action pointing at
   `http://<hub-host>:8000/api/webhooks/unifi/<WEBHOOK_TOKEN>?site=<siteId>`.
   Webhooks don't need the hub sign-in; the token in the URL authenticates them.
5. **Monitor** shows what needs attention across your sites. **Dashboards** has templates to copy and edit.
6. **AI assistant** → pick the site, window and provider, then **Summarise**, and ask follow-up
   questions in the conversation below it.

### Configuration

Deployment values live in `.env`; [.env.example](.env.example) documents each one. The polling
interval, data retention, webhook token, UniFi API address, AI provider keys and models, and the
Grafana address start from `.env` and can then be changed by administrators under
**Administration → Settings**. Saved values override `.env`, take effect without a restart and
are stored in the database (keys encrypted). Ports stay in `.env` because Docker applies them
before the hub starts.

| Variable | Purpose |
|---|---|
| `HUB_USERNAME` / `HUB_PASSWORD` | The first administrator, created on the first start. Later users are managed in the hub. |
| `HUB_SECRET_KEY` | Encrypts stored UniFi API keys and AI keys. Back it up with the database; changing it makes saved keys unreadable. |
| `WEBHOOK_TOKEN` | Secret part of the webhook URL. Use a long random value. |
| `RETENTION_DAYS` | Days of site health and ISP history to keep (default 365, `0` keeps everything). Alarms, cases and AI runs are kept. |
| `GRAFANA_ANONYMOUS` | `true` lets anyone who can reach Grafana view its dashboards without a login (default `false`). |

The hub logs a warning at start-up, and shows it under Setup, for any unsafe value (default
webhook token, missing secret key).

### Users and roles

Everyone signs in with their own username and password. Every user can use Monitor, Alarms,
Dashboards, the AI assistant and Cases; roles add access to:

| Permission | Gives access to |
|---|---|
| Configuration | Setup: UniFi accounts, monitored sites, the alarm webhook, AI agents |
| Grafana | The Grafana link on Dashboards |
| Administration | Hub settings, users and roles |

Built-in roles: **Administrator** (everything; can't be changed, so the hub can't be locked out),
**Operator** (Configuration and Grafana) and **Viewer** (none of the extras). Administrators can
add their own roles. Scripts can call the API with HTTP Basic using a hub user's credentials.

## Development

```bash
cd backend
python -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
pytest                                   # SQLite by default
TEST_DATABASE_URL=postgresql+psycopg://... pytest   # against Postgres
uvicorn app.main:app --reload            # uses sqlite:///./hub.db unless DATABASE_URL is set
```

Web interface (React + TypeScript, Vite):

```bash
cd frontend
npm ci
npm run dev        # http://localhost:5173, proxies /api to the hub on :8000
npm run build      # type-checks, then builds frontend/dist, which the hub serves
```

Colours, fonts, spacing and status colours all come from `frontend/src/styles/tokens.css`.

Schema changes go through Alembic migrations in `backend/migrations`. After changing
`app/models.py`, run `alembic revision --autogenerate -m "what changed"` from `backend/`
and review the generated file; `tests/test_production.py` fails if models and migrations differ.

The Grafana dashboard JSON is generated by `scripts/build_grafana_dashboard.py`.

## API overview

| Method | Path | Purpose |
|---|---|---|
| POST | `/api/webhooks/unifi/{token}?site=&host=` | Receive a UniFi alarm webhook |
| GET | `/api/alarms`, `/api/alarms/{id}`, `/api/alarms-stream` | Query alarms; live feed (server-sent events) |
| GET/POST | `/api/alarms/{id}/comments` | Read or add local alarm comments |
| GET/POST/PUT | `/api/cases`, `/api/cases/{id}` | Create and edit snapshot-based investigation cases |
| POST | `/api/discover` | Discover consoles and sites for an API key without saving |
| GET/POST/DELETE | `/api/connections` | Manage UniFi accounts (keys encrypted at rest) |
| POST | `/api/connections/{id}/discover`, `/sync` | Refresh the catalogue / poll now |
| GET/PATCH | `/api/sites`, `/api/sites/{id}` | List sites with latest health; toggle monitoring |
| GET | `/api/hosts`, `/api/devices`, `/api/stats` | Inventory and totals |
| GET/POST/PUT | `/api/cases`, `/api/cases/{id}` | Investigation cases |
| GET | `/api/monitoring/priority` | Ranked issues across monitored sites |
| PUT | `/api/sites/{id}/overlay`, `/api/alarms/{id}/overlay` | Hub name, description and flag for a site or alarm |
| GET/POST | `/api/sites/{id}/comments` | Site comments |
| GET/POST/DELETE | `/api/mutes`, `/api/mutes/{id}` | Mute issues (until clear, until a date, permanently) |
| GET/PUT/DELETE | `/api/alarm-types`, `/api/alarm-rules`, `/api/alarm-rules/{id}` | Alarm types seen and their display rules |
| POST | `/api/alarms/relocate` | Look again for the site of alarms that have none |
| GET/POST/DELETE | `/api/grafana/dashboards`, `/api/grafana/pins`, `/api/grafana/starter` | Grafana dashboards shown in the hub |
| GET/POST/PUT/DELETE | `/api/dashboards`, `/api/dashboards/{id}` | Native dashboards |
| POST | `/api/dashboards/query` | Run a widget's queries |
| GET | `/api/health` | Health and database check (no sign-in) |
| GET/POST | `/api/agents`, `/api/agents/{id}/run`, `/api/runs/{id}` | Agents and AI runs |

## Licence

MIT. Grafana OSS is AGPLv3 and runs as a separate, unmodified container.
