from datetime import datetime, timedelta, timezone
from collections import defaultdict, deque
import os
import re
from threading import Lock
from time import monotonic

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.security import OAuth2PasswordBearer, OAuth2PasswordRequestForm
from jose import JWTError, jwt
from passlib.context import CryptContext
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy.orm import Session

from backend.app.database import get_db
from backend.app.models.user import User
from sqlalchemy import text


# ============================================================
# CONFIG
# ============================================================

SECRET_KEY = os.getenv("JWT_SECRET_KEY")
if not SECRET_KEY or len(SECRET_KEY) < 32:
    raise RuntimeError("Set JWT_SECRET_KEY to a random secret of at least 32 characters in the backend environment.")
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = int(os.getenv("JWT_ACCESS_TOKEN_MINUTES", "60"))
if ACCESS_TOKEN_EXPIRE_MINUTES < 1:
    raise RuntimeError("JWT_ACCESS_TOKEN_MINUTES must be at least 1")
AUTH_RATE_LIMIT_PER_MINUTE = int(os.getenv("AUTH_RATE_LIMIT_PER_MINUTE", "10"))
if AUTH_RATE_LIMIT_PER_MINUTE < 1:
    raise RuntimeError("AUTH_RATE_LIMIT_PER_MINUTE must be at least 1")
AUTH_RATE_WINDOW_SECONDS = 60
_auth_attempts = defaultdict(deque)
_auth_attempts_lock = Lock()


def _apply_auth_rate_limit(action: str, request: Request):
    client = request.client
    client_address = client.host if client and client.host else "unknown"
    key = (action, client_address)
    now = monotonic()
    cutoff = now - AUTH_RATE_WINDOW_SECONDS
    with _auth_attempts_lock:
        attempts = _auth_attempts[key]
        while attempts and attempts[0] <= cutoff:
            attempts.popleft()
        if len(attempts) >= AUTH_RATE_LIMIT_PER_MINUTE:
            retry_after = max(1, int(AUTH_RATE_WINDOW_SECONDS - (now - attempts[0])))
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many sign-in attempts. Wait a minute and try again.",
                headers={"Retry-After": str(retry_after)},
            )
        attempts.append(now)
        if len(_auth_attempts) > 10000:
            for stale_key in [name for name, values in _auth_attempts.items() if not values or values[-1] <= cutoff]:
                _auth_attempts.pop(stale_key, None)


def limit_registration_attempts(request: Request):
    _apply_auth_rate_limit("register", request)


def limit_login_attempts(request: Request):
    _apply_auth_rate_limit("login", request)


# ============================================================
# PASSWORD SECURITY
# ============================================================

pwd_context = CryptContext(
    schemes=["bcrypt"],
    deprecated="auto",
)


def hash_password(password: str) -> str:
    return pwd_context.hash(password)


def verify_password(password: str, hashed_password: str) -> bool:
    return pwd_context.verify(password, hashed_password)


# ============================================================
# JWT
# ============================================================

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/auth/login")


def create_access_token(user_id: int, token_version: int = 0) -> str:
    expire = datetime.now(timezone.utc) + timedelta(
        minutes=ACCESS_TOKEN_EXPIRE_MINUTES
    )

    payload = {
        "sub": str(user_id),
        "ver": token_version,
        "exp": expire,
    }

    return jwt.encode(
        payload,
        SECRET_KEY,
        algorithm=ALGORITHM,
    )


# ============================================================
# SCHEMAS
# ============================================================

class RegisterRequest(BaseModel):
    name: str = Field(min_length=2, max_length=80)
    email: str = Field(min_length=5, max_length=254)
    password: str = Field(min_length=12, max_length=72)

    @field_validator("name")
    @classmethod
    def trim_name(cls, value):
        value = value.strip()
        if not value:
            raise ValueError("Enter your name")
        return value

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value):
        value = value.strip().lower()
        if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", value):
            raise ValueError("Enter a valid email address")
        return value

    @field_validator("password")
    @classmethod
    def validate_bcrypt_length(cls, value):
        if len(value.encode("utf-8")) > 72:
            raise ValueError("Password must be no longer than 72 bytes")
        return value


class UserResponse(BaseModel):
    id: int
    name: str
    email: str
    monthly_income: float = 0

    model_config = ConfigDict(from_attributes=True)


# ============================================================
# ROUTER
# ============================================================

router = APIRouter(
    prefix="/auth",
    tags=["Authentication"],
)


# ============================================================
# REGISTER
# ============================================================

@router.post("/register", response_model=UserResponse, dependencies=[Depends(limit_registration_attempts)])
def register(
    data: RegisterRequest,
    db: Session = Depends(get_db),
):
    existing_user = db.query(User).filter(User.email == data.email).first()

    if existing_user:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Email already registered",
        )

    new_user = User(
        name=data.name,
        email=data.email,
        password_hash=hash_password(data.password),
    )

    default_categories = [
        ("Food", "expense", "Utensils", "Food, groceries, and meals"),
        ("Travel", "expense", "Car", "Getting around or travelling"),
        ("Shopping", "expense", "ShoppingBag", "Things you buy"),
        ("Home", "expense", "House", "Rent and home costs"),
        ("Bills", "expense", "Lightbulb", "Electricity, phone, internet, and other bills"),
        ("Health", "expense", "Pill", "Medicine and health care"),
        ("Entertainment", "expense", "Gamepad2", "Games, films, and fun activities"),
        ("Education", "expense", "BookOpen", "Classes, books, and learning"),
        ("Personal Care", "expense", "SprayCan", "Haircuts and personal care"),
        ("Other Expenses", "expense", "Package", "Spending that fits no other group"),
        ("Salary", "income", "Banknote", "Pay from a job"),
        ("Business Income", "income", "BriefcaseBusiness", "Money earned from a business"),
        ("Freelance Income", "income", "Laptop", "Money earned from freelance work"),
        ("Investments", "income", "ChartNoAxesCombined", "Money earned from investments"),
        ("Gifts", "income", "Gift", "Money received as a gift"),
        ("Other Income", "income", "HandCoins", "Money received from another source"),
    ]
    try:
        db.add(new_user)
        db.flush()
        for name, kind, icon_key, description in default_categories:
            db.execute(text("""INSERT INTO categories(user_id,name,kind,icon_key,description,is_default,is_active)
                VALUES(:uid,:name,:kind,:icon,:description,TRUE,TRUE)"""), {
                "uid": new_user.id, "name": name, "kind": kind,
                "icon": icon_key, "description": description,
            })
        db.commit()
        db.refresh(new_user)
    except Exception as exc:
        db.rollback()
        if "users_email_key" in str(exc) or "unique" in str(exc).lower():
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Email already registered") from exc
        raise HTTPException(status_code=500, detail="Could not finish setting up your account") from exc

    return new_user


# ============================================================
# LOGIN
# ============================================================

@router.post("/login", dependencies=[Depends(limit_login_attempts)])
def login(
    form_data: OAuth2PasswordRequestForm = Depends(),
    db: Session = Depends(get_db),
):
    user = (
        db.query(User)
        .filter(User.email == form_data.username.strip().lower())
        .first()
    )

    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
        )

    if not verify_password(
        form_data.password,
        user.password_hash,
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
        )

    token = create_access_token(user.id, user.token_version or 0)

    return {
        "access_token": token,
        "token_type": "bearer",
        "user": {
            "id": user.id,
            "name": user.name,
            "email": user.email,
        },
    }


# ============================================================
# CURRENT USER
# ============================================================

def get_current_user(
    token: str = Depends(oauth2_scheme),
    db: Session = Depends(get_db),
):
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={
            "WWW-Authenticate": "Bearer"
        },
    )

    try:
        payload = jwt.decode(
            token,
            SECRET_KEY,
            algorithms=[ALGORITHM],
        )

        user_id = payload.get("sub")

        if user_id is None:
            raise credentials_exception

        user_id = int(user_id)
        token_version = payload.get("ver")
        if not isinstance(token_version, int):
            raise credentials_exception

    except (JWTError, ValueError):
        raise credentials_exception

    user = db.query(User).filter(User.id == user_id).first()

    if user is None or user.token_version != token_version:
        raise credentials_exception

    return user


@router.get(
    "/me",
    response_model=UserResponse,
)
def get_me(
    current_user: User = Depends(get_current_user),
):
    return current_user


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    current_user.token_version = (current_user.token_version or 0) + 1
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
