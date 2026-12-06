from sqlalchemy import create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.orm import declarative_base, sessionmaker
import os
from dotenv import load_dotenv


# ============================================================
# LOAD ENVIRONMENT VARIABLES
# ============================================================

load_dotenv()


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

    if app_env.strip().lower() == "production" and url.get_backend_name() == "postgresql":
        sslmode = url.query.get("sslmode")
        if sslmode == "disable":
            raise RuntimeError("Production PostgreSQL connections must use TLS")
        if sslmode is None:
            url = url.set(query={**dict(url.query), "sslmode": "require"})
    return url


database_url = build_database_url(DATABASE_URL, os.getenv("APP_ENV", "development"))
connect_args = {}
if database_url.get_backend_name() == "postgresql" and database_url.get_driver_name() == "psycopg2":
    connect_args["connect_timeout"] = int(os.getenv("DB_CONNECT_TIMEOUT_SECONDS", "5"))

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
