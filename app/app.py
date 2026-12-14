"""Idea Graveyard (مقبرة الأفكار): a place to bury project ideas that died.

One Flask app, one PostgreSQL database, one entity: an "idea".

Configuration comes only from environment variables (DB_HOST, DB_PORT, DB_NAME,
DB_USER, DB_PASSWORD, SEED_DEMO, RUNTIME). The database is always reached by the
hostname in DB_HOST ("db"): a Docker container name, a Compose service name or a
Kubernetes Service name, never an IP address.
"""

import logging
import os
import socket
import sys
import threading
import time
from contextlib import contextmanager
from logging.handlers import RotatingFileHandler
from urllib.parse import urlsplit

import psycopg2
import psycopg2.errors
from psycopg2 import sql
from psycopg2.extras import RealDictCursor
from flask import (
    Flask,
    abort,
    flash,
    g,
    jsonify,
    redirect,
    render_template,
    render_template_string,
    request,
    url_for,
)

# --------------------------------------------------------------------------
# Configuration
# --------------------------------------------------------------------------

HOSTNAME = socket.gethostname()  # Pod name in Kubernetes, container ID in Docker

DB_HOST = os.environ.get("DB_HOST", "db")
_raw_port = os.environ.get("DB_PORT", "").strip()
try:
    DB_PORT = int(_raw_port) if _raw_port else 5432
    _port_warning = None
except ValueError:
    DB_PORT = 5432
    _port_warning = f"DB_PORT={_raw_port!r} is not a number, using 5432"
DB_NAME = os.environ.get("DB_NAME", "graveyard")
DB_USER = os.environ.get("DB_USER", "graveyard")
DB_PASSWORD = os.environ.get("DB_PASSWORD", "")
SEED_DEMO = os.environ.get("SEED_DEMO", "false").strip().lower() in ("1", "true", "yes", "on")
RUNTIME = os.environ.get("RUNTIME", "local")
LOG_DIR = os.environ.get("LOG_DIR", "/app/logs")

CATEGORIES = ["Startup", "App", "Side Project", "Business", "Life Plan", "Other"]
MAX_LEN = {"title": 120, "cause_of_death": 200, "epitaph": 500, "category": 30, "buried_by": 60}
LABELS = {
    "title": "Title",
    "cause_of_death": "Cause of death",
    "epitaph": "Epitaph",
    "category": "Category",
    "buried_by": "Buried by",
}
CREATE_FIELDS = ("title", "cause_of_death", "epitaph", "category", "buried_by")
EDITABLE_FIELDS = ("cause_of_death", "epitaph", "category")
SORTS = {
    "newest": "buried_at DESC, id DESC",
    "mourned": "rip_count DESC, buried_at DESC, id DESC",
}
SCHEMA_LOCK_KEY = 4242

# --------------------------------------------------------------------------
# Logging: stdout and /app/logs/graveyard.log (the bind mount)
# --------------------------------------------------------------------------

log = logging.getLogger("graveyard")
log.setLevel(logging.INFO)
log.propagate = False
_formatter = logging.Formatter("%(asctime)s %(message)s", "%Y-%m-%d %H:%M:%S")

_stdout_handler = logging.StreamHandler(sys.stdout)
_stdout_handler.setFormatter(_formatter)
log.addHandler(_stdout_handler)

try:
    os.makedirs(LOG_DIR, exist_ok=True)
    _file_handler = RotatingFileHandler(
        os.path.join(LOG_DIR, "graveyard.log"),
        maxBytes=5 * 1024 * 1024,
        backupCount=3,
        encoding="utf-8",
    )
    _file_handler.setFormatter(_formatter)
    log.addHandler(_file_handler)
except OSError as exc:
    # Never crash because of logging: keep going with stdout only.
    log.warning("WARNING cannot write to %s (%s); logging to stdout only", LOG_DIR, exc)


def event(kind, message):
    """Log one line like: BURIED id=7 "Uber for camels" by Abdullah [served_by=3f2a...]"""
    log.info("%s %s [served_by=%s]", kind, message, HOSTNAME)


def short_error(exc):
    text = str(exc).strip()
    return text.splitlines()[0] if text else exc.__class__.__name__


# --------------------------------------------------------------------------
# Database
# --------------------------------------------------------------------------

CREATE_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS ideas (
    id             SERIAL PRIMARY KEY,
    title          VARCHAR(120) NOT NULL,
    cause_of_death VARCHAR(200) NOT NULL,
    epitaph        TEXT,
    category       VARCHAR(30)  NOT NULL DEFAULT 'Other',
    buried_by      VARCHAR(60)  NOT NULL DEFAULT 'Anonymous',
    rip_count      INTEGER      NOT NULL DEFAULT 0,
    buried_at      TIMESTAMPTZ  NOT NULL DEFAULT now()
)
"""

# (title, cause_of_death, epitaph, category, buried_by, rip_count, days_ago)
DEMO_IDEAS = [
    ("Uber for camels",
     "Not enough camels in the city, far too much sand in the app.",
     "Fast, furious, and occasionally spitting.",
     "Startup", "Mohamed", 12, 41),
    ("Social network for plants",
     "Zero daily active users. They were plants.",
     "Photosynthesized its last post.",
     "App", "Abdullah", 7, 27),
    ("NFT of my homework",
     "The professor right-clicked and saved it.",
     "Non-fungible, non-submitted.",
     "Side Project", "Anonymous", 3, 15),
    ("AI that writes excuses",
     "Missed its own launch and could not think of an excuse.",
     "It had a reason for everything except this.",
     "Business", "Mohamed", 9, 6),
    ("Gym membership I'd actually use",
     "Paid for twelve months. Went twice.",
     "Gone, but never sore.",
     "Life Plan", "Abdullah", 21, 2),
]


def connect():
    """A brand-new connection for every request: no global connection, no pool,
    so the app heals by itself when the DB container is deleted and recreated."""
    return psycopg2.connect(
        host=DB_HOST,
        port=DB_PORT,
        dbname=DB_NAME,
        user=DB_USER,
        password=DB_PASSWORD,
        connect_timeout=3,
    )


_schema_ready = False
_schema_lock = threading.Lock()


def ensure_schema():
    """Create the table (and the demo data) once per process.

    Gunicorn runs 2 workers (and Kubernetes runs several Pods), all starting at
    the same time, so the work is serialised with a PostgreSQL advisory lock.
    If anything fails the connection is closed, which also releases the lock.
    """
    global _schema_ready
    if _schema_ready:
        return
    with _schema_lock:
        if _schema_ready:
            return
        conn = connect()
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT pg_advisory_lock(%s)", (SCHEMA_LOCK_KEY,))
                cur.execute(CREATE_TABLE_SQL)
                seeded = 0
                if SEED_DEMO:
                    cur.execute("SELECT COUNT(*) FROM ideas")
                    if cur.fetchone()[0] == 0:
                        for title, cause, epitaph, category, by, rips, days in DEMO_IDEAS:
                            cur.execute(
                                "INSERT INTO ideas (title, cause_of_death, epitaph, category,"
                                " buried_by, rip_count, buried_at)"
                                " VALUES (%s, %s, %s, %s, %s, %s, now() - make_interval(days => %s))",
                                (title, cause, epitaph, category, by, rips, days),
                            )
                        seeded = len(DEMO_IDEAS)
                conn.commit()
                cur.execute("SELECT pg_advisory_unlock(%s)", (SCHEMA_LOCK_KEY,))
                conn.commit()
        finally:
            conn.close()
        _schema_ready = True
        event("DB", f"ready at {DB_HOST}:{DB_PORT}, table ideas ok")
        if seeded:
            event("SEEDED", f"{seeded} demo ideas")


@contextmanager
def db_cursor():
    """Open a connection, yield a dict cursor, commit, and always close."""
    ensure_schema()
    conn = connect()
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            yield cur
        conn.commit()
    finally:
        conn.close()


def wait_for_db():
    """Startup: retry the DB every 2 s for up to 60 s, logging each attempt.

    Runs in a background thread so Gunicorn workers finish booting right away
    (/whoami answers even while the DB is still starting). If the DB is still
    down after 60 s, the next request that needs it tries again.
    """
    deadline = time.monotonic() + 60
    attempt = 0
    while True:
        attempt += 1
        try:
            ensure_schema()
            return
        except psycopg2.Error as exc:
            if time.monotonic() >= deadline:
                event("DB", f"still unreachable after 60s ({short_error(exc)}); will retry on the next request")
                return
            event("WAITING", f"for db at {DB_HOST}:{DB_PORT}, attempt {attempt}: {short_error(exc)}")
            time.sleep(2)


# --------------------------------------------------------------------------
# Data access (parameterised queries only)
# --------------------------------------------------------------------------

def list_ideas(category="", q="", sort="newest"):
    where, params = [], []
    if category:
        where.append("category = %s")
        params.append(category)
    if q:
        escaped = q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        where.append("title ILIKE %s")
        params.append(f"%{escaped}%")
    query = "SELECT * FROM ideas"
    if where:
        query += " WHERE " + " AND ".join(where)
    query += " ORDER BY " + SORTS.get(sort, SORTS["newest"])  # fixed strings, not user input
    with db_cursor() as cur:
        cur.execute(query, params)
        return cur.fetchall()


def get_stats():
    with db_cursor() as cur:
        cur.execute("SELECT COUNT(*) AS buried, COALESCE(SUM(rip_count), 0) AS rips FROM ideas")
        stats = dict(cur.fetchone())
        cur.execute(
            "SELECT id, title, rip_count FROM ideas WHERE rip_count > 0"
            " ORDER BY rip_count DESC, buried_at ASC LIMIT 1"
        )
        stats["most_mourned"] = cur.fetchone()
        return stats


def get_idea(idea_id):
    with db_cursor() as cur:
        cur.execute("SELECT * FROM ideas WHERE id = %s", (idea_id,))
        return cur.fetchone()


def create_idea(values):
    with db_cursor() as cur:
        cur.execute(
            "INSERT INTO ideas (title, cause_of_death, epitaph, category, buried_by)"
            " VALUES (%s, %s, %s, %s, %s) RETURNING *",
            (values["title"], values["cause_of_death"], values.get("epitaph"),
             values["category"], values["buried_by"]),
        )
        idea = cur.fetchone()
    event("BURIED", f'id={idea["id"]} "{idea["title"]}" by {idea["buried_by"]}')
    return idea


def rip_idea(idea_id):
    with db_cursor() as cur:
        # atomic: the database does the +1, so concurrent clicks are never lost
        cur.execute(
            "UPDATE ideas SET rip_count = rip_count + 1 WHERE id = %s RETURNING *",
            (idea_id,),
        )
        idea = cur.fetchone()
    if idea:
        event("RIP", f'id={idea["id"]} "{idea["title"]}" rip_count={idea["rip_count"]}')
    return idea


def update_idea(idea_id, values):
    # Column names come only from EDITABLE_FIELDS; every value is a parameter.
    columns = [name for name in EDITABLE_FIELDS if name in values]
    assignments = sql.SQL(", ").join(
        sql.SQL("{} = {}").format(sql.Identifier(name), sql.Placeholder()) for name in columns
    )
    query = sql.SQL("UPDATE ideas SET {} WHERE id = {} RETURNING *").format(
        assignments, sql.Placeholder()
    )
    with db_cursor() as cur:
        cur.execute(query, [values[name] for name in columns] + [idea_id])
        idea = cur.fetchone()
    if idea:
        event("UPDATED", f'id={idea["id"]} "{idea["title"]}" fields={",".join(columns)}')
    return idea


def delete_idea(idea_id):
    with db_cursor() as cur:
        cur.execute("DELETE FROM ideas WHERE id = %s RETURNING id, title", (idea_id,))
        idea = cur.fetchone()
    if idea:
        event("EXHUMED", f'id={idea["id"]} "{idea["title"]}"')
    return idea


# --------------------------------------------------------------------------
# Validation (shared by the HTML forms and the JSON API)
# --------------------------------------------------------------------------

def validate(data, creating):
    """Return (clean_values, error_message). Only known fields are kept."""
    fields = CREATE_FIELDS if creating else EDITABLE_FIELDS
    values = {}
    for name in fields:
        if data.get(name) is None:
            continue
        if not isinstance(data[name], str):
            return None, f"{LABELS[name]} must be text."
        values[name] = data[name].strip()

    if creating:
        for name in ("title", "cause_of_death"):
            if not values.get(name):
                return None, f"{LABELS[name]} is required."
        values["category"] = values.get("category") or "Other"
        values["buried_by"] = values.get("buried_by") or "Anonymous"
    elif "cause_of_death" in values and not values["cause_of_death"]:
        return None, "Cause of death is required."

    for name, value in values.items():
        if len(value) > MAX_LEN[name]:
            return None, f"{LABELS[name]} is too long (max {MAX_LEN[name]} characters)."
    if "category" in values and values["category"] not in CATEGORIES:
        return None, "Category must be one of: " + ", ".join(CATEGORIES) + "."
    if "epitaph" in values:
        values["epitaph"] = values["epitaph"] or None
    return values, None


def to_json(idea):
    data = dict(idea)
    if data.get("buried_at") is not None:
        data["buried_at"] = data["buried_at"].isoformat()
    return data


# --------------------------------------------------------------------------
# Flask app
# --------------------------------------------------------------------------

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "idea-graveyard-demo-only")  # signs flash messages
app.json.sort_keys = False
app.json.ensure_ascii = False


@app.context_processor
def footer_info():
    return {
        "served_by": HOSTNAME,
        "runtime": RUNTIME,
        "db_addr": f"{DB_HOST}:{DB_PORT}",
        "db_ok": g.get("db_ok", True),
        "categories": CATEGORIES,
    }


def wants_json():
    return request.path.startswith("/api/") or request.path == "/health"


MESSAGE_PAGE = """{% extends "base.html" %}
{% block title %}{{ heading }}{% endblock %}
{% block content %}
<section class="panel message">
  <div class="message-icon">{{ icon }}</div>
  <h2>{{ heading }}</h2>
  <p>{{ text }}</p>
  <p><a class="btn" href="{{ url_for('index') }}">Back to the graveyard</a></p>
</section>
{% endblock %}"""


def message_page(status, icon, heading, text):
    return render_template_string(MESSAGE_PAGE, icon=icon, heading=heading, text=text), status


@app.errorhandler(psycopg2.Error)
def database_error(exc):
    global _schema_ready
    if isinstance(exc, psycopg2.errors.UndefinedTable):
        _schema_ready = False  # the table vanished (fresh volume): recreate it next time
    g.db_ok = False
    event("DBERROR", f"{request.method} {request.path}: {short_error(exc)}")
    if wants_json():
        return jsonify({"error": "database unreachable", "db": "unreachable", "db_host": DB_HOST}), 503
    return message_page(
        503, "🌫️", "The graveyard is foggy",
        f"The database at {DB_HOST}:{DB_PORT} is not answering right now. "
        "Give it a few seconds and refresh.",
    )


@app.errorhandler(404)
def not_found(exc):
    if wants_json():
        return jsonify({"error": "not found"}), 404
    return message_page(404, "🪦", "Nothing buried here", "That grave does not exist (or it was already exhumed).")


@app.errorhandler(405)
def method_not_allowed(exc):
    if wants_json():
        return jsonify({"error": "method not allowed"}), 405
    return message_page(405, "🚫", "Not like that", "That action is not allowed here.")


def back_to_list(idea_id=None):
    """Where to go after a POST: the page the user came from (same host only)."""
    target = url_for("index")
    if request.referrer:
        ref = urlsplit(request.referrer)
        if ref.netloc == request.host and ref.path == target:
            target = ref.path + (f"?{ref.query}" if ref.query else "")
    return target + (f"#idea-{idea_id}" if idea_id else "")


# ---- HTML pages ------------------------------------------------------------

def render_graveyard(error=None, form=None, status=200):
    category = request.args.get("category", "")
    if category not in CATEGORIES:
        category = ""
    q = request.args.get("q", "").strip()[:MAX_LEN["title"]]
    sort = request.args.get("sort", "newest")
    if sort not in SORTS:
        sort = "newest"
    ideas = list_ideas(category, q, sort)
    stats = get_stats()
    return render_template(
        "index.html",
        ideas=ideas,
        stats=stats,
        filters={"category": category, "q": q, "sort": sort},
        filtered=bool(category or q),
        error=error,
        form=form or {},
    ), status


@app.get("/")
def index():
    return render_graveyard()


@app.post("/ideas")
def bury():
    form = request.form.to_dict()
    values, error = validate(form, creating=True)
    if error:
        return render_graveyard(error=error, form=form, status=400)
    idea = create_idea(values)
    flash(f"“{idea['title']}” has been laid to rest. 🕯️")
    return redirect(url_for("index") + f"#idea-{idea['id']}")


@app.post("/ideas/<int:idea_id>/rip")
def rip(idea_id):
    if not rip_idea(idea_id):
        abort(404)
    return redirect(back_to_list(idea_id))


@app.route("/ideas/<int:idea_id>/edit", methods=["GET", "POST"])
def edit(idea_id):
    idea = get_idea(idea_id)
    if not idea:
        abort(404)
    if request.method == "GET":
        return render_template("edit.html", idea=idea, form=idea, error=None)

    form = request.form.to_dict()
    values, error = validate(form, creating=False)
    if not error and not values:
        error = "Nothing to update."
    if error:
        shown = dict(idea)
        shown.update(form)
        return render_template("edit.html", idea=idea, form=shown, error=error), 400
    idea = update_idea(idea_id, values)
    if not idea:
        abort(404)
    flash(f"The tombstone of “{idea['title']}” was re-engraved.")
    return redirect(url_for("index") + f"#idea-{idea_id}")


@app.post("/ideas/<int:idea_id>/delete")
def exhume(idea_id):
    idea = delete_idea(idea_id)
    if not idea:
        abort(404)
    flash(f"“{idea['title']}” was exhumed. It is free to haunt someone else.")
    return redirect(back_to_list())


# ---- JSON API --------------------------------------------------------------

def json_body():
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else None


@app.get("/api/ideas")
def api_list():
    return jsonify([to_json(idea) for idea in list_ideas()])


@app.post("/api/ideas")
def api_create():
    data = json_body()
    if data is None:
        return jsonify({"error": "send a JSON object with title and cause_of_death"}), 400
    values, error = validate(data, creating=True)
    if error:
        return jsonify({"error": error}), 400
    idea = create_idea(values)
    response = jsonify(to_json(idea))
    response.headers["Location"] = url_for("api_get", idea_id=idea["id"])
    return response, 201


@app.get("/api/ideas/<int:idea_id>")
def api_get(idea_id):
    idea = get_idea(idea_id)
    if not idea:
        return jsonify({"error": f"idea {idea_id} not found"}), 404
    return jsonify(to_json(idea))


@app.put("/api/ideas/<int:idea_id>")
def api_update(idea_id):
    data = json_body()
    if data is None:
        return jsonify({"error": "send a JSON object"}), 400
    values, error = validate(data, creating=False)
    if error:
        return jsonify({"error": error}), 400
    if not values:
        return jsonify({"error": "nothing to update; editable fields: " + ", ".join(EDITABLE_FIELDS)}), 400
    idea = update_idea(idea_id, values)
    if not idea:
        return jsonify({"error": f"idea {idea_id} not found"}), 404
    return jsonify(to_json(idea))


@app.post("/api/ideas/<int:idea_id>/rip")
def api_rip(idea_id):
    idea = rip_idea(idea_id)
    if not idea:
        return jsonify({"error": f"idea {idea_id} not found"}), 404
    return jsonify(to_json(idea))


@app.delete("/api/ideas/<int:idea_id>")
def api_delete(idea_id):
    idea = delete_idea(idea_id)
    if not idea:
        return jsonify({"error": f"idea {idea_id} not found"}), 404
    return jsonify({"exhumed": idea["id"]})


# ---- Infrastructure endpoints --------------------------------------------

@app.get("/health")
def health():
    body = {"status": "ok", "db": "connected", "db_host": DB_HOST,
            "served_by": HOSTNAME, "runtime": RUNTIME}
    try:
        with db_cursor() as cur:
            cur.execute("SELECT 1")
            cur.fetchone()
    except psycopg2.Error as exc:
        body.update(status="error", db="unreachable", error=short_error(exc))
        return jsonify(body), 503
    return jsonify(body)


@app.get("/whoami")
def whoami():
    # Never touches the database: used by the liveness probe and the scaling demo.
    return HOSTNAME, 200, {"Content-Type": "text/plain; charset=utf-8"}


# --------------------------------------------------------------------------
# Startup (runs once in every Gunicorn worker)
# --------------------------------------------------------------------------

if _port_warning:
    log.warning("WARNING %s", _port_warning)
event("STARTUP", f"pid={os.getpid()} runtime={RUNTIME} db={DB_HOST}:{DB_PORT} seed_demo={SEED_DEMO}")
threading.Thread(target=wait_for_db, name="wait-for-db", daemon=True).start()
