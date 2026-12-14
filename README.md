# ⚰️ Idea Graveyard (مقبرة الأفكار)

*Where good ideas go to rest.*

A small web app where people bury project ideas that died. Each idea becomes a
tombstone with its title, cause of death, an epitaph and who buried it. Visitors
press **🕯️ RIP** to pay their respects, edit the epitaph, or exhume the idea.

Every page footer shows **which container or Pod served the request**, so you can
watch Kubernetes spread requests across replicas when you scale up.

OS-2 final project: Docker, Docker Compose and Kubernetes.
The full, step-by-step demo walkthrough is in **[docs/COMMANDS.md](docs/COMMANDS.md)**.

## Features

- **One entity, full CRUD**: `idea`
  - Create: bury an idea (web form or `POST /api/ideas`)
  - Read: graveyard page with stats, search by title, filter by category, sort by newest or most mourned
  - Update: press RIP (atomic `rip_count + 1`) or edit the cause of death, epitaph and category
  - Delete: exhume an idea (with a confirm prompt)
- JSON API for every operation, used by the demo `curl` commands
- `/health` checks the database; `/whoami` returns the container or Pod name
- Logs go to stdout **and** to `/app/logs/graveyard.log` (the bind mount)
- Stack: Python 3.12, Flask, Gunicorn (2 workers), PostgreSQL 16. No external CDNs, so it works offline.

## Architecture

```
Docker / Docker Compose
  browser ──► localhost:5000 ──► [ graveyard-app container ] ──(graveyard-net, host "db")──► [ db container ]
                                  Flask + Gunicorn                                           postgres:16-alpine
                                  ./logs ◄── bind mount ──► /app/logs                                │
                                                                                                    ▼
                                                                          named volume graveyard-data
                                                                          → /var/lib/postgresql/data

Kubernetes (Minikube)
  browser ──► NodePort 30080 ──► Service graveyard-app ──► Pods graveyard-app (×2, scale to 3)
                                                                │  (Service name "db")
                                                                ▼
                                                  Service db (ClusterIP 5432) ──► Pod graveyard-db (×1)
                                                                                         │
                                                                                         ▼
                                                                          PVC graveyard-db-pvc (1Gi)
```

The app always reaches PostgreSQL by the **name** `db` (from `DB_HOST`), never by IP:
it is the container name with `docker run`, the service name in Compose, and the
Service name in Kubernetes.

## Quick start: Docker Compose

```bash
docker compose up -d --build
bash scripts/smoke_test.sh            # every endpoint, exits 1 on failure
open http://localhost:5000            # or just visit it in a browser
docker compose down                   # never add -v: it deletes the data volume
```

## Quick start: Kubernetes (Minikube)

```bash
minikube start --driver=docker
docker build -t idea-graveyard-app:1.0 .
minikube image load idea-graveyard-app:1.0
kubectl apply -f k8s/
kubectl rollout status deployment/graveyard-db
kubectl rollout status deployment/graveyard-app
URL=$(minikube service graveyard-app --url)
curl $URL/health
kubectl scale deployment graveyard-app --replicas=3
for i in $(seq 1 10); do curl -s $URL/whoami; echo; done
```

`imagePullPolicy: Never` makes Kubernetes use the image loaded into Minikube
instead of trying Docker Hub.

## API

| Method | Path | Description |
|---|---|---|
| `GET` | `/api/ideas` | All ideas, newest first (JSON array) |
| `POST` | `/api/ideas` | Body `{title, cause_of_death, epitaph?, category?, buried_by?}` → `201` + the idea, or `400 {"error": ...}` |
| `GET` | `/api/ideas/<id>` | One idea, or `404` |
| `PUT` | `/api/ideas/<id>` | Partial update of `cause_of_death`, `epitaph`, `category` → `200` / `400` / `404` |
| `POST` | `/api/ideas/<id>/rip` | Pay respects (`rip_count + 1`) → the updated idea |
| `DELETE` | `/api/ideas/<id>` | Exhume → `200 {"exhumed": id}` / `404` |
| `GET` | `/health` | Runs `SELECT 1` → `200 {"status":"ok","db":"connected","db_host":"db","served_by":...,"runtime":...}`, or `503` with `"db":"unreachable"` |
| `GET` | `/whoami` | Plain-text hostname (Pod name in Kubernetes, container ID in Docker). Never touches the DB. |

Categories: `Startup`, `App`, `Side Project`, `Business`, `Life Plan`, `Other` (default).
Limits: title 120, cause of death 200, epitaph 500, buried by 60 characters.

```bash
curl -X POST http://localhost:5000/api/ideas \
  -H "Content-Type: application/json" \
  -d '{"title":"Uber for camels","cause_of_death":"No camels","buried_by":"Abdullah"}'
```

## Configuration

| Variable | Used for | Docker (`app.env`) | Compose | Kubernetes |
|---|---|---|---|---|
| `DB_HOST` | database hostname | `db` | `db` | `db` (ConfigMap) |
| `DB_PORT` | database port | `5432` | `5432` | `5432` (ConfigMap) |
| `DB_NAME` / `DB_USER` / `DB_PASSWORD` | credentials | `graveyard` / `graveyard` / `rip123` | from `.env` | name from ConfigMap, user and password from Secret |
| `SEED_DEMO` | insert 5 demo ideas into an empty table | `true` | `true` | `true` |
| `RUNTIME` | shown in the footer and `/health` | `docker` | `docker-compose` | `kubernetes` |

`db.env`, `app.env` and `.env` are committed on purpose: they hold demo values, not real secrets.

## Requirements → files

| Requirement | Covered by |
|---|---|
| Web app + backend + database, 1 entity with Create/Read/Update/Delete | Flask + PostgreSQL, entity `idea` ([app/app.py](app/app.py)) |
| A. Dockerfile, custom image with name:tag, run from it | [Dockerfile](Dockerfile) → `idea-graveyard-app:1.0` |
| B. App and DB in separate containers, published port | containers `graveyard-app` + `db`, `-p 5000:5000` |
| C. Named volume persistence + bind mount + the difference | `graveyard-data` → `/var/lib/postgresql/data`; `./logs:/app/logs`; section below |
| D. Custom bridge network, connect by name, not IP | `graveyard-net`, `DB_HOST=db`, `/health` shows `db_host` |
| E. Compose: app from Dockerfile, DB, env vars, named volume, port, network; data survives stop/start/down/up | [compose.yaml](compose.yaml), [.env](.env) |
| F. DB Deployment ×1 + ClusterIP; App Deployment ×2 + NodePort; labels/selectors; Service name; apply/get; scale to 3 | [k8s/](k8s/) `00`–`06`; `/whoami` shows the load balancing |

## Named volume vs bind mount

- **Named volume** (`graveyard-data`): Docker creates and manages it (under
  `/var/lib/docker/volumes/`). It lives independently of any container, so the
  database survives `docker rm -f db` and `docker compose down`. Use it for data
  the app owns, like a database. (`docker compose down -v` *would* delete it.)
- **Bind mount** (`./logs:/app/logs`): a folder on the host that you choose is
  mapped straight into the container. Both sides see the same files instantly:
  the app writes `graveyard.log` and you read it with `cat logs/graveyard.log`;
  you write a file on the host and the container can read it. Use it for logs,
  config or source code during development.

## Repository layout

```
app/            Flask app (app.py), templates, static/style.css, requirements.txt
k8s/            Secret, PVC, DB Deployment + Service, ConfigMap, App Deployment + Service
docs/           COMMANDS.md: the demo walkthrough
scripts/        smoke_test.sh
logs/           bind-mount target (kept empty in git)
Dockerfile, .dockerignore, compose.yaml, db.env, app.env, .env
```
