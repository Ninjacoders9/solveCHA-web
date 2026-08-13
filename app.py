from flask import Flask, render_template, request, redirect, url_for, session, flash, jsonify, g
from authlib.integrations.flask_client import OAuth
from werkzeug.security import generate_password_hash, check_password_hash
from functools import wraps
import hashlib
import json
import os
import secrets
import sqlite3
import time
import requests

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# Render's filesystem is ephemeral on free web services.
# For a real deployment, set DATABASE_PATH to a persistent disk path or migrate to Postgres.
DB_PATH = os.environ.get("DATABASE_PATH", os.path.join(BASE_DIR, "data", "solvecha.db"))

app = Flask(__name__)
API_BASE_URL = os.environ.get("SOLECHA_API_BASE", "http://node24.lunes.host:3291").rstrip("/")
LTC_PAYMENT_ADDRESS = os.environ.get("LTC_PAYMENT_ADDRESS", "")
PLAN_PRICE_USD = 5
PLAN_DAILY_LIMIT = 200

GOOGLE_CLIENT_ID = os.environ.get("GOOGLE_CLIENT_ID", "")
GOOGLE_CLIENT_SECRET = os.environ.get("GOOGLE_CLIENT_SECRET", "")
GOOGLE_OAUTH_ENABLED = bool(GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET)

oauth = OAuth(app)
if GOOGLE_OAUTH_ENABLED:
    oauth.register(
        name="google",
        client_id=GOOGLE_CLIENT_ID,
        client_secret=GOOGLE_CLIENT_SECRET,
        server_metadata_url="https://accounts.google.com/.well-known/openid-configuration",
        client_kwargs={"scope": "openid email profile"},
    )
app.secret_key = os.environ.get("SECRET_KEY", secrets.token_hex(32))
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
)

def get_db():
    if "db" not in g:
        os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
    return g.db

@app.teardown_appcontext
def close_db(_exc=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()

def now_ms():
    return int(time.time() * 1000)

def hash_api_key(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()

def init_db():
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    con = sqlite3.connect(DB_PATH)
    con.executescript("""
    CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        email TEXT UNIQUE NOT NULL,
        username TEXT NOT NULL,
        password_hash TEXT,
        google_sub TEXT UNIQUE,
        avatar_url TEXT,
        auth_provider TEXT NOT NULL DEFAULT 'google',
        created_at INTEGER NOT NULL
    );

    CREATE TABLE IF NOT EXISTS api_keys (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL,
        name TEXT NOT NULL,
        prefix TEXT NOT NULL,
        key_hash TEXT NOT NULL,
        created_at INTEGER NOT NULL,
        last_used_at INTEGER,
        revoked INTEGER NOT NULL DEFAULT 0
    );

    CREATE TABLE IF NOT EXISTS usage_events (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL,
        api_key_id INTEGER,
        event TEXT NOT NULL,
        provider TEXT,
        status TEXT NOT NULL,
        latency_ms INTEGER,
        created_at INTEGER NOT NULL,
        details TEXT
    );

    CREATE TABLE IF NOT EXISTS subscriptions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER UNIQUE NOT NULL,
        plan TEXT NOT NULL,
        daily_limit INTEGER NOT NULL,
        active INTEGER NOT NULL DEFAULT 0,
        starts_at INTEGER,
        ends_at INTEGER
    );

    CREATE TABLE IF NOT EXISTS payment_requests (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL,
        plan TEXT NOT NULL,
        amount_usd REAL NOT NULL,
        payment_method TEXT NOT NULL,
        txid TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'pending',
        created_at INTEGER NOT NULL
    );
    """)
    # Lightweight SQLite migrations for older deployments.
    columns = {row[1] for row in con.execute("PRAGMA table_info(users)").fetchall()}
    if "google_sub" not in columns:
        con.execute("ALTER TABLE users ADD COLUMN google_sub TEXT")
    if "avatar_url" not in columns:
        con.execute("ALTER TABLE users ADD COLUMN avatar_url TEXT")
    if "auth_provider" not in columns:
        con.execute("ALTER TABLE users ADD COLUMN auth_provider TEXT DEFAULT 'google'")
    con.commit()
    con.close()

def current_user():
    uid = session.get("user_id")
    if not uid:
        return None
    return get_db().execute(
        "SELECT id,email,username,created_at,google_sub,avatar_url,auth_provider FROM users WHERE id=?",
        (uid,)
    ).fetchone()

def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not current_user():
            return redirect(url_for("login"))
        return view(*args, **kwargs)
    return wrapped

def get_subscription(user_id):
    return get_db().execute(
        "SELECT * FROM subscriptions WHERE user_id=?",
        (user_id,)
    ).fetchone()

def subscription_active(user_id):
    row = get_subscription(user_id)
    if not row or not row["active"]:
        return False
    if row["ends_at"] and row["ends_at"] < now_ms():
        return False
    return True

def api_health():
    try:
        r = requests.get(f"{API_BASE_URL}/health", timeout=4)
        return r.ok, r.json() if "application/json" in r.headers.get("content-type","") else {}
    except Exception:
        return False, {}

@app.context_processor
def inject_globals():
    user = current_user()
    return {
        "current_user": user,
        "brand_name": "SoleCHA",
        "brand_domain": "solvecha.com",
        "plan_price_usd": PLAN_PRICE_USD,
        "plan_daily_limit": PLAN_DAILY_LIMIT,
        "subscription": get_subscription(user["id"]) if user else None,
        "google_oauth_enabled": GOOGLE_OAUTH_ENABLED,
    }

@app.before_request
def ensure_db():
    init_db()

@app.get("/health")
def health():
    return jsonify({"ok": True, "service": "SoleCHA"})

@app.get("/")
def home():
    return render_template("index.html")

@app.get("/register")
def register():
    if current_user():
        return redirect(url_for("dashboard"))
    return render_template("register.html")

@app.get("/login")
def login():
    if current_user():
        return redirect(url_for("dashboard"))
    return render_template("login.html")

@app.get("/auth/google")
def google_login():
    if not GOOGLE_OAUTH_ENABLED:
        flash("Google login is not configured yet.", "error")
        return redirect(url_for("login"))

    callback_scheme = "http" if app.debug else "https"
    redirect_uri = url_for("google_callback", _external=True, _scheme=callback_scheme)
    return oauth.google.authorize_redirect(redirect_uri)

@app.get("/auth/google/callback")
def google_callback():
    if not GOOGLE_OAUTH_ENABLED:
        return redirect(url_for("login"))

    try:
        token = oauth.google.authorize_access_token()
        userinfo = token.get("userinfo")
        if not userinfo:
            userinfo = oauth.google.userinfo(token=token)
    except Exception:
        flash("Google sign-in failed. Please try again.", "error")
        return redirect(url_for("login"))

    google_sub = str(userinfo.get("sub", "")).strip()
    email = str(userinfo.get("email", "")).strip().lower()
    email_verified = bool(userinfo.get("email_verified", False))
    display_name = str(userinfo.get("name", "")).strip() or email.split("@")[0]
    avatar = str(userinfo.get("picture", "")).strip()

    if not google_sub or not email or not email_verified:
        flash("Google did not return a verified email address.", "error")
        return redirect(url_for("login"))

    con = get_db()
    user = con.execute(
        "SELECT id FROM users WHERE google_sub=? OR email=? LIMIT 1",
        (google_sub, email)
    ).fetchone()

    if user:
        con.execute("""
            UPDATE users
            SET google_sub=?, username=?, avatar_url=?, auth_provider='google'
            WHERE id=?
        """, (google_sub, display_name[:100], avatar, user["id"]))
        user_id = user["id"]
    else:
        cur = con.execute("""
            INSERT INTO users(
                email,username,password_hash,google_sub,avatar_url,auth_provider,created_at
            ) VALUES(?,?,?,?,?,'google',?)
        """, (email, display_name[:100], None, google_sub, avatar, now_ms()))
        user_id = cur.lastrowid

    con.commit()
    session.clear()
    session["user_id"] = user_id
    return redirect(url_for("dashboard"))

@app.get("/logout")
def logout():
    session.clear()
    return redirect(url_for("home"))

@app.get("/dashboard")
@login_required
def dashboard():
    user = current_user()

    keys = get_db().execute("""
        SELECT id,name,prefix,created_at,last_used_at,revoked
        FROM api_keys
        WHERE user_id=?
        ORDER BY id DESC
    """, (user["id"],)).fetchall()

    return render_template("dashboard.html", keys=keys)

@app.get("/docs")
def docs():
    return render_template("docs.html")


@app.get("/pricing")
def pricing():
    return render_template("pricing.html")

@app.route("/checkout", methods=["GET", "POST"])
@login_required
def checkout():
    user = current_user()

    if request.method == "POST":
        txid = request.form.get("txid", "").strip()

        if len(txid) < 20:
            flash("Enter a valid Litecoin transaction ID.", "error")
            return render_template(
                "checkout.html",
                ltc_address=LTC_PAYMENT_ADDRESS
            )

        existing = get_db().execute(
            "SELECT id FROM payment_requests WHERE txid=?",
            (txid,)
        ).fetchone()

        if existing:
            flash("That transaction ID has already been submitted.", "error")
            return render_template(
                "checkout.html",
                ltc_address=LTC_PAYMENT_ADDRESS
            )

        get_db().execute("""
            INSERT INTO payment_requests(
                user_id,plan,amount_usd,payment_method,txid,status,created_at
            ) VALUES(?,?,?,?,?,'pending',?)
        """, (
            user["id"], "pro-200", PLAN_PRICE_USD, "LTC", txid, now_ms()
        ))
        get_db().commit()

        return redirect(url_for("payment_pending"))

    return render_template(
        "checkout.html",
        ltc_address=LTC_PAYMENT_ADDRESS
    )

@app.get("/payment-pending")
@login_required
def payment_pending():
    user = current_user()
    payment = get_db().execute("""
        SELECT * FROM payment_requests
        WHERE user_id=?
        ORDER BY id DESC LIMIT 1
    """, (user["id"],)).fetchone()

    return render_template("payment_pending.html", payment=payment)

@app.get("/api-status")
def api_status_page():
    ok, payload = api_health()
    return jsonify({
        "online": ok,
        "api_base": API_BASE_URL,
        "upstream": payload
    })

@app.post("/admin/payments/<int:payment_id>/approve")
@login_required
def approve_payment(payment_id):
    user = current_user()
    # Lightweight owner/admin check for this website.
    # Set ADMIN_EMAIL in Render for the account allowed to approve payments.
    admin_email = os.environ.get("ADMIN_EMAIL", "").strip().lower()
    if not admin_email or user["email"].lower() != admin_email:
        return jsonify({"ok": False, "error": "forbidden"}), 403

    payment = get_db().execute(
        "SELECT * FROM payment_requests WHERE id=?",
        (payment_id,)
    ).fetchone()
    if not payment:
        return jsonify({"ok": False, "error": "not found"}), 404

    starts = now_ms()
    ends = starts + (30 * 24 * 60 * 60 * 1000)

    get_db().execute(
        "UPDATE payment_requests SET status='approved' WHERE id=?",
        (payment_id,)
    )

    current = get_db().execute(
        "SELECT id FROM subscriptions WHERE user_id=?",
        (payment["user_id"],)
    ).fetchone()

    if current:
        get_db().execute("""
            UPDATE subscriptions
            SET plan=?,daily_limit=?,active=1,starts_at=?,ends_at=?
            WHERE user_id=?
        """, ("pro-200", PLAN_DAILY_LIMIT, starts, ends, payment["user_id"]))
    else:
        get_db().execute("""
            INSERT INTO subscriptions(
                user_id,plan,daily_limit,active,starts_at,ends_at
            ) VALUES(?,?,?,1,?,?)
        """, (
            payment["user_id"], "pro-200", PLAN_DAILY_LIMIT, starts, ends
        ))

    get_db().commit()
    return jsonify({"ok": True})

@app.get("/admin/payments")
@login_required
def admin_payments():
    user = current_user()
    admin_email = os.environ.get("ADMIN_EMAIL", "").strip().lower()
    if not admin_email or user["email"].lower() != admin_email:
        return redirect(url_for("dashboard"))

    rows = get_db().execute("""
        SELECT payment_requests.*, users.email, users.username
        FROM payment_requests
        JOIN users ON users.id=payment_requests.user_id
        ORDER BY payment_requests.id DESC
    """).fetchall()

    return render_template("admin_payments.html", payments=rows)

@app.post("/api-keys/create")
@login_required
def create_key():
    user = current_user()
    name = request.form.get("name", "Default key").strip()[:40] or "Default key"

    raw = "sc_" + secrets.token_urlsafe(32)
    prefix = raw[:12]

    get_db().execute("""
        INSERT INTO api_keys(user_id,name,prefix,key_hash,created_at,revoked)
        VALUES(?,?,?,?,?,0)
    """, (user["id"], name, prefix, hash_api_key(raw), now_ms()))
    get_db().commit()

    session["new_api_key"] = raw
    return redirect(url_for("dashboard"))

@app.get("/api-keys/new")
@login_required
def get_new_key_once():
    return jsonify({"key": session.pop("new_api_key", None)})

@app.post("/api-keys/<int:key_id>/revoke")
@login_required
def revoke_key(key_id):
    user = current_user()
    get_db().execute(
        "UPDATE api_keys SET revoked=1 WHERE id=? AND user_id=?",
        (key_id, user["id"])
    )
    get_db().commit()
    return redirect(url_for("dashboard"))

@app.post("/api-keys/<int:key_id>/delete")
@login_required
def delete_key(key_id):
    user = current_user()
    get_db().execute(
        "DELETE FROM api_keys WHERE id=? AND user_id=?",
        (key_id, user["id"])
    )
    get_db().commit()
    return redirect(url_for("dashboard"))

def authenticate_api_key():
    auth = request.headers.get("Authorization", "")
    if not auth.startswith("Bearer "):
        return None
    raw = auth[7:].strip()
    if not raw:
        return None

    return get_db().execute("""
        SELECT * FROM api_keys
        WHERE key_hash=? AND revoked=0
    """, (hash_api_key(raw),)).fetchone()

def log_api_event(key, event, provider="demo", status="success", latency_ms=20, details=None):
    get_db().execute(
        "UPDATE api_keys SET last_used_at=? WHERE id=?",
        (now_ms(), key["id"])
    )
    get_db().execute("""
        INSERT INTO usage_events(
            user_id,api_key_id,event,provider,status,latency_ms,created_at,details
        ) VALUES(?,?,?,?,?,?,?,?)
    """, (
        key["user_id"], key["id"], event, provider, status,
        latency_ms, now_ms(), json.dumps(details or {})
    ))
    get_db().commit()

@app.get("/api/v1/status")
def api_status():
    key = authenticate_api_key()
    if not key:
        return jsonify({"ok": False, "error": "unauthorized"}), 401

    log_api_event(key, "status_check", details={"mode": "testing"})

    return jsonify({
        "ok": True,
        "service": "SoleCHA",
        "domain": "solvecha.com",
        "mode": "captcha-testing",
        "message": "API key is valid."
    })


@app.get("/api/upstream/health")
@login_required
def upstream_health():
    ok, payload = api_health()
    return jsonify({"ok": ok, "upstream": payload}), 200 if ok else 503

@app.post("/api/v1/detect")
def api_detect():
    key = authenticate_api_key()
    if not key:
        return jsonify({"ok": False, "error": "unauthorized"}), 401

    payload = request.get_json(silent=True) or {}
    provider = str(payload.get("provider", "unknown"))[:50]
    challenge_type = str(payload.get("challenge_type", "unknown"))[:50]

    log_api_event(
        key,
        "detect",
        provider=provider,
        latency_ms=24,
        details={"challenge_type": challenge_type}
    )

    return jsonify({
        "ok": True,
        "provider": provider,
        "challenge_type": challenge_type,
        "detected": provider != "unknown",
        "latency_ms": 24
    })

if __name__ == "__main__":
    init_db()
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)))
