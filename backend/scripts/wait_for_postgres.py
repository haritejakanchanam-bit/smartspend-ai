#!/usr/bin/env python3
"""Wait for PostgreSQL to be ready with retries."""

from __future__ import annotations

import os
import sys
import time

from sqlalchemy import create_engine, text


def main() -> int:
    database_url = os.getenv(
        "DATABASE_URL",
        "postgresql+psycopg2://smartspend_test:temporary_test_password@localhost:5432/smartspend_test",
    )

    engine = create_engine(database_url)

    for i in range(30):
        try:
            with engine.connect() as conn:
                conn.execute(text("SELECT 1"))
            print("PostgreSQL is ready!")
            return 0
        except Exception as e:
            if i == 29:
                print(f"PostgreSQL not ready after 30 attempts: {e}", file=sys.stderr)
                return 1
            time.sleep(1)

    return 1


if __name__ == "__main__":
    sys.exit(main())