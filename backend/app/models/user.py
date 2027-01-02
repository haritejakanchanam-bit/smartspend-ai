from sqlalchemy import BigInteger, Boolean, Column, Float, Integer, String, Text

from ..database import Base


class User(Base):
    __tablename__ = "users"

    id = Column(
        Integer,
        primary_key=True,
        index=True,
    )

    name = Column(
        String,
        nullable=False,
    )

    email = Column(
        String,
        unique=True,
        nullable=False,
    )

    password_hash = Column(
        String,
        nullable=False,
    )

    monthly_income = Column(Float, nullable=False, default=0)

    token_version = Column(Integer, nullable=False, default=0, server_default="0")
    email_verified = Column(Boolean, nullable=False, default=False, server_default="false")
    is_privacy_admin = Column(Boolean, nullable=False, default=False, server_default="false")
    mfa_enabled = Column(Boolean, nullable=False, default=False, server_default="false")
    mfa_secret_encrypted = Column(Text, nullable=True)
    pending_email = Column(String, nullable=True)
    mfa_last_totp_step = Column(BigInteger, nullable=True)
