from sqlalchemy import create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.orm import declarative_base, sessionmaker
import os
from dotenv import load_dotenv


# ============================================================
# LOAD ENVIRONMENT VARIABLES
# ============================================================

# Load .env but don't override already-set environment variables
# This allows tests to set their own values before importing this module
load_dotenv(override=False)


# ============================================================
# DATABASE CONFIGURATION
# ============================================================

DATABASE_URL = os.getenv("DATABASE_URL")

if not DATABASE_URL:
    raise RuntimeError(
        "DATABASE_URL is not set in the .env file"
    )


# ============================================================
# DATABASE ENGINE
# ============================================================

def build_database_url(raw_url: str, app_env: str = "development"):
    """Normalize provider URLs and require encrypted PostgreSQL in production.

    Render and several other hosts expose URLs using the legacy ``postgres://``
    scheme. SQLAlchemy's supported psycopg2 dialect is ``postgresql+psycopg2``.
    Hosted PostgreSQL providers support TLS when ``sslmode=require`` is set.
    The application refuses production PostgreSQL URLs that explicitly disable
    TLS; keep the connection URL private in the host's secret settings.
    """
    url = make_url(raw_url)
    if url.drivername in {"postgres", "postgresql"}:
        url = url.set(drivername="postgresql+psycopg2")

    if app_env.strip().lower() in {"production", "staging"} and url.get_backend_name() != "postgresql":
        raise RuntimeError("Staging and production DATABASE_URL must use PostgreSQL")
    if app_env.strip().lower() in {"production", "staging"} and url.get_backend_name() == "postgresql":
        sslmode = url.query.get("sslmode")
        host = (url.host or "").lower()
        # Allow sslmode=disable only for local test databases (CI, local dev)
        if sslmode == "disable" and host not in {"localhost", "127.0.0.1", "::1"}:
            raise RuntimeError("Production PostgreSQL connections must use TLS")
        if sslmode is None:
            url = url.set(query={**dict(url.query), "sslmode": "require"})
    return url


database_url = build_database_url(DATABASE_URL, os.getenv("APP_ENV", "development"))
connect_args = {}
if database_url.get_backend_name() == "postgresql" and database_url.get_driver_name() == "psycopg2":
    connect_args["connect_timeout"] = int(os.getenv("DB_CONNECT_TIMEOUT_SECONDS", "5"))

# Connection pool settings optimized for Supabase free tier (transaction pooler on port 6543)
# Supabase free tier has a 60-connection limit; keep pool small to avoid exhaustion
# Only apply pool settings for PostgreSQL; SQLite uses default pool
if database_url.get_backend_name() == "postgresql" and database_url.get_driver_name() == "psycopg2":
    pool_size = int(os.getenv("DB_POOL_SIZE", "2"))
    max_overflow = int(os.getenv("DB_MAX_OVERFLOW", "3"))
    pool_timeout = int(os.getenv("DB_POOL_TIMEOUT", "10"))
    pool_recycle = int(os.getenv("DB_POOL_RECYCLE", "1800"))  # 30 minutes, below Supabase idle timeout
    engine = create_engine(
        database_url,
        pool_pre_ping=True,
        pool_size=pool_size,
        max_overflow=max_overflow,
        pool_timeout=pool_timeout,
        pool_recycle=pool_recycle,
        connect_args=connect_args,
    )
else:
    engine = create_engine(
        database_url,
        pool_pre_ping=True,
        connect_args=connect_args,
    )


# ============================================================
# DATABASE SESSION
# ============================================================

SessionLocal = sessionmaker(
    autocommit=False,
    autoflush=False,
    bind=engine,
)


# ============================================================
# SQLALCHEMY BASE
# ============================================================

Base = declarative_base()


# ============================================================
# DATABASE DEPENDENCY
# ============================================================================

def get_db():
    db = SessionLocal()

    try:
        yield db
    finally:
        db.close()
