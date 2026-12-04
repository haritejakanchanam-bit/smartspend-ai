import os
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from .database import engine
from . import auth
from .category_api import router as category_router
from .finance_api import router as finance_router
from .tax_api import router as tax_router


APP_ENV = os.getenv("APP_ENV", "development").strip().lower()
if APP_ENV not in {"development", "test", "production"}:
    raise RuntimeError("APP_ENV must be development, test, or production")

raw_origins = os.getenv("FRONTEND_ORIGINS", "").strip()
if raw_origins:
    ALLOWED_ORIGINS = [origin.strip().rstrip("/") for origin in raw_origins.split(",") if origin.strip()]
elif APP_ENV == "production":
    raise RuntimeError("Set FRONTEND_ORIGINS to the exact HTTPS frontend origin(s) in production")
else:
    ALLOWED_ORIGINS = ["http://localhost:5173", "http://127.0.0.1:5173"]

for origin in ALLOWED_ORIGINS:
    parsed = urlsplit(origin)
    if not parsed.netloc or parsed.path or parsed.query or parsed.fragment:
        raise RuntimeError("FRONTEND_ORIGINS must contain only scheme and host origins")
    if APP_ENV == "production" and parsed.scheme != "https":
        raise RuntimeError("Production FRONTEND_ORIGINS must use HTTPS")

if APP_ENV == "production":
    if engine.url.get_backend_name() != "postgresql":
        raise RuntimeError("Production DATABASE_URL must use PostgreSQL")
    if engine.url.query.get("sslmode") not in {"require", "verify-ca", "verify-full"}:
        raise RuntimeError("Production DATABASE_URL must require PostgreSQL TLS with sslmode=require or stronger")


app = FastAPI(
    title="SmartSpend API",
    description="SmartSpend Personal Finance API",
    version="2.0.0",
)


# ============================================================
# AUTHENTICATION ROUTER
# ============================================================

app.include_router(auth.router)
app.include_router(category_router)
app.include_router(finance_router)
app.include_router(tax_router)


# ============================================================
# CORS
# ============================================================

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)


@app.get("/")
def home():
    return {
        "message": "SmartSpend API is running",
        "status": "success",
        "version": "2.0.0",
    }


@app.get("/health")
def health():
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        return {"status": "healthy", "database": "connected"}
    except SQLAlchemyError as exc:
        raise HTTPException(status_code=503, detail={"status": "unavailable", "database": "unavailable"}) from exc


@app.get("/api")
def api_status():
    return {
        "message": "SmartSpend API",
        "version": "2.0.0",
        "endpoints": {
            "authentication": "/auth",
            "transactions": "/transactions",
            "categories": "/categories",
            "budgets": "/budgets",
            "savings_goal": "/savings-goal",
            "tax": "/tax",
        },
    }


@app.get("/test")
def test():
    return {
        "message": "SmartSpend backend is working correctly"
    }
