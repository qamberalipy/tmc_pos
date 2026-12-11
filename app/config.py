import logging
import os
import secrets
from datetime import timedelta
from dotenv import load_dotenv

# Load .env file
load_dotenv()

DB_URI = os.getenv("DB_URI")


def _load_secret_key():
    """Load SECRET_KEY from env, or persist a strong per-instance random key."""
    env_key = os.environ.get("SECRET_KEY")
    if env_key:
        return env_key

    if os.environ.get("REQUIRE_SECRET_KEY") == "1":
        raise RuntimeError("SECRET_KEY environment variable is required")

    project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    instance_dir = os.path.join(project_root, "instance")
    key_path = os.path.join(instance_dir, "secret_key")
    os.makedirs(instance_dir, exist_ok=True)

    if not os.path.exists(key_path):
        candidate = secrets.token_hex(32)
        try:
            fd = os.open(key_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(candidate)
        except FileExistsError:
            pass

    logging.getLogger("tmc.security").warning(
        "SECRET_KEY env var is not set; using instance/secret_key. Set SECRET_KEY in production."
    )
    with open(key_path, "r", encoding="utf-8") as fh:
        return fh.read().strip()


class Config:
    SECRET_KEY = _load_secret_key()
    # print("Using databa?se URI:", DB_URI)
    SQLALCHEMY_DATABASE_URI = DB_URI
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SECURE = os.environ.get("SESSION_COOKIE_SECURE", "0") == "1"
    SESSION_COOKIE_SAMESITE = "Lax"
    PERMANENT_SESSION_LIFETIME = timedelta(hours=12)
    
    # THE FIX: Tell SQLAlchemy to handle Neon's serverless connection drops
    SQLALCHEMY_ENGINE_OPTIONS = {
        "pool_pre_ping": True,  # Ping the DB first; if dead, grab a fresh one transparently
        "pool_recycle": 300,    # Recycle connections every 5 minutes before Neon kills them
        "pool_timeout": 30,     # Wait up to 30 seconds for a connection during cold starts
        "pool_size": 10,        # Standard connection pool size
        "max_overflow": 5,      # Allow 5 extra connections during traffic spikes
        "connect_args": {
            "connect_timeout": 15,
            "keepalives": 1,
            "keepalives_idle": 30,
            "keepalives_interval": 10,
            "keepalives_count": 5,
        },
    }