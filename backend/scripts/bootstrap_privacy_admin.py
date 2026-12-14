"""Grant the privacy-operator role to an existing verified staging account."""

import argparse
import getpass
import os
import sys


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", choices=("staging",), required=True)
    parser.add_argument("--email", required=True)
    args = parser.parse_args(argv)
    if os.getenv("APP_ENV", "").strip().lower() != "staging":
        print("Role changes are allowed only with APP_ENV=staging.", file=sys.stderr)
        return 2
    try:
        from backend.app.database import engine
        from backend.app.models.user import User
        from sqlalchemy.orm import Session

        with engine.connect() as connection:
            if connection.dialect.name != "postgresql":
                raise RuntimeError("Staging PostgreSQL is required")
            database_name = connection.exec_driver_sql("SELECT current_database()").scalar_one()
        print(f"Target database: {database_name}. Connection details are withheld.")
        if input(f"Type STAGING::{database_name} to continue: ").strip() != f"STAGING::{database_name}":
            return 2
        db = Session(engine)
        try:
            user = db.query(User).filter(User.email == args.email.strip().lower()).one_or_none()
            if user is None or not user.email_verified:
                print("An existing email-verified account is required; no change made.", file=sys.stderr)
                return 2
            if getpass.getpass("Type GRANT PRIVACY OPERATOR to confirm: ") != "GRANT PRIVACY OPERATOR":
                return 2
            user.is_privacy_admin = True
            db.commit()
            print("Privacy operator role granted to the named staging account.")
            return 0
        finally:
            db.close()
    except Exception:
        print("Staging role operation stopped; review configuration privately.", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
