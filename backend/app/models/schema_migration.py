from sqlalchemy import Column, DateTime, Integer, String, func

from ..database import Base


class SchemaMigration(Base):
    __tablename__ = "schema_migrations"

    version = Column(String(80), primary_key=True)
    checksum = Column(String(64), nullable=False)
    source = Column(String(24), nullable=False, default="migration")
    covered_through = Column(Integer, nullable=False, default=0, server_default="0")
    applied_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
