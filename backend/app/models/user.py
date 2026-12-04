from sqlalchemy import Column, Float, Integer, String

from backend.app.database import Base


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
