"""Process one bounded email outbox batch; never logs payloads or credentials."""

import argparse
import os
import sys


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", choices=("staging", "production"), required=True)
    parser.add_argument("--limit", type=int, default=20)
    args = parser.parse_args(argv)
    app_env = os.getenv("APP_ENV", "").strip().lower()
    if app_env not in {"staging", "production"} or not 1 <= args.limit <= 100:
        print("Outbox worker requires APP_ENV=staging or production and a batch limit from 1 to 100.", file=sys.stderr)
        return 2
    if app_env != args.target:
        print(f"APP_ENV ({app_env}) does not match --target ({args.target}).", file=sys.stderr)
        return 2
    try:
        from backend.app.database import SessionLocal
        from backend.app.notifications import process_outbox_batch
        result = process_outbox_batch(SessionLocal, limit=args.limit)
        print("Outbox batch complete: " + ", ".join(f"{key}={value}" for key, value in result.items()))
        return 0
    except Exception:
        print("Outbox batch stopped; no email content or secrets were logged.", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
