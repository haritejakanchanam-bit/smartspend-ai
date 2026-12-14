
"""Read-only schema/migration inspection with an explicit staging baseline path."""

from __future__ import annotations

import argparse
import hashlib
import os
import sys
from pathlib import Path

from sqlalchemy import inspect, select

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.migrate import discover_migrations, plan


def _normalize_columns(columns):
    return tuple(columns or ())


def _foreign_key_signature(constraint):
    return (
        tuple(constraint.get("constrained_columns") or ()),
        constraint.get("referred_table"),
        tuple(constraint.get("referred_columns") or ()),
        tuple(sorted((constraint.get("options") or {}).items())),
    )


def _unique_signature(columns):
    return tuple(columns or ())


def _normalize_sql(value):
    return " ".join(
        str(value if value is not None else "").lower().replace('"', "").split()
    )


def inspect_schema(connection):
    inspector = inspect(connection)
    tables = sorted(inspector.get_table_names())
    result = {"tables": {}, "ledger": None, "model_drift": []}

    for table in tables:
        if connection.dialect.name == "sqlite":
            # SQLite PRAGMA avoids unsupported expression-index reflection.
            quoted_table = connection.dialect.identifier_preparer.quote(table)

            index_rows = connection.exec_driver_sql(
                f"PRAGMA index_list({quoted_table})"
            ).mappings().all()

            index_names = [
                row["name"]
                for row in index_rows
                if not row["name"].startswith("sqlite_autoindex_")
            ]

            # Inspect actual UNIQUE constraints without invoking SQLAlchemy's
            # expression-based unique-index reflection.
            unique_constraints = []

            for index in index_rows:
                if index["unique"] and index["origin"] == "u":
                    quoted_index = (
                        connection.dialect.identifier_preparer.quote(
                            index["name"]
                        )
                    )

                    columns_in_index = [
                        row["name"]
                        for row in connection.exec_driver_sql(
                            f"PRAGMA index_info({quoted_index})"
                        ).mappings()
                        if row["name"] is not None
                    ]

                    unique_constraints.append({
                        "name": index["name"],
                        "column_names": columns_in_index,
                    })

        else:
            index_names = [
                item.get("name")
                for item in inspector.get_indexes(table)
            ]

            unique_constraints = inspector.get_unique_constraints(table)

        columns = inspector.get_columns(table)
        check_constraints = inspector.get_check_constraints(table)
        foreign_keys = inspector.get_foreign_keys(table)

        result["tables"][table] = {
            "columns": [column["name"] for column in columns],
            "column_details": {
                column["name"]: {
                    "type": str(column["type"]).upper(),
                    "nullable": bool(column["nullable"]),
                }
                for column in columns
            },
            "primary_key": tuple(
                inspector.get_pk_constraint(table).get("constrained_columns") or ()
            ),
            "check_constraints": check_constraints,
            "foreign_keys": foreign_keys,
            "unique_constraints": unique_constraints,
            "indexes": sorted(set(name for name in index_names if name)),
        }

    if "schema_migrations" in tables:
        from backend.app.models.schema_migration import SchemaMigration

        result["ledger"] = [
            dict(row)
            for row in connection.execute(
                select(SchemaMigration.__table__)
            ).mappings().all()
        ]

    from backend.app.database import Base
    from backend.app.models import (
        finance,
        privacy,
        tax,
        transaction,
        user,
        schema_migration,
    )  # noqa: F401

    expected_tables = set(Base.metadata.tables)

    for extra_table in sorted(set(tables) - expected_tables):
        result["model_drift"].append(f"unexpected table: {extra_table}")

    for table_name, table in Base.metadata.tables.items():
        if table_name not in result["tables"]:
            result["model_drift"].append(f"missing table: {table_name}")
            continue

        actual = set(result["tables"][table_name]["columns"])
        actual_details = result["tables"][table_name]["column_details"]

        for column in table.columns:
            if column.name not in actual:
                result["model_drift"].append(
                    f"missing column: {table_name}.{column.name}"
                )
                continue

            actual_column = actual_details[column.name]
            expected_type = column.type.compile(
                dialect=connection.dialect
            ).upper()
            actual_type = actual_column["type"]

            if (
                actual_type != expected_type
                and actual_type.split("(", 1)[0]
                != expected_type.split("(", 1)[0]
            ):
                result["model_drift"].append(
                    f"column type differs: {table_name}.{column.name} "
                    f"expected {expected_type}, actual {actual_type}"
                )

            if actual_column["nullable"] != column.nullable:
                result["model_drift"].append(
                    f"column nullability differs: {table_name}.{column.name}"
                )

        expected_pk = tuple(
            column.name for column in table.primary_key.columns
        )
        actual_pk = tuple(result["tables"][table_name]["primary_key"])

        if expected_pk != actual_pk:
            result["model_drift"].append(
                f"primary key differs: {table_name}"
            )

        actual_checks = {
            item.get("name")
            for item in result["tables"][table_name]["check_constraints"]
        }
        actual_check_sql = {
            _normalize_sql(item.get("sqltext"))
            for item in result["tables"][table_name]["check_constraints"]
        }

        expected_check_sql = set()
        expected_checks = {
            constraint.name
            for constraint in table.constraints
            if constraint.__class__.__name__ == "CheckConstraint"
            and constraint.name
        }

        for constraint in table.constraints:
            if (
                constraint.__class__.__name__ == "CheckConstraint"
                and constraint.name not in actual_checks
            ):
                result["model_drift"].append(
                    f"missing check constraint: {table_name}.{constraint.name}"
                )
            elif constraint.__class__.__name__ == "CheckConstraint":
                expected_check_sql.add(
                    _normalize_sql(constraint.sqltext)
                )

        if actual_check_sql != expected_check_sql:
            result["model_drift"].append(
                f"check constraint expression differs: {table_name}"
            )

        for name in sorted(
            (actual_checks - {None}) - expected_checks
        ):
            result["model_drift"].append(
                f"unexpected check constraint: {table_name}.{name}"
            )

        actual_fks = {
            _foreign_key_signature(item)
            for item in result["tables"][table_name]["foreign_keys"]
        }

        expected_fks = {
            (
                tuple(item.parent.name for item in constraint.elements),
                constraint.referred_table.name,
                tuple(item.column.name for item in constraint.elements),
                tuple(
                    sorted(
                        constraint.ondelete
                        and (("ondelete", constraint.ondelete),)
                        or ()
                    )
                ),
            )
            for constraint in table.foreign_key_constraints
        }

        for signature in sorted(expected_fks - actual_fks, key=str):
            result["model_drift"].append(
                f"missing foreign key: {table_name}.{signature[0]} "
                f"-> {signature[1]}.{signature[2]}"
            )

        for signature in sorted(actual_fks - expected_fks, key=str):
            result["model_drift"].append(
                f"unexpected foreign key: {table_name}.{signature[0]} "
                f"-> {signature[1]}.{signature[2]}"
            )

        actual_uniques = {
            _unique_signature(item.get("column_names"))
            for item in result["tables"][table_name]["unique_constraints"]
        }

        expected_uniques = {
            tuple(column.name for column in constraint.columns)
            for constraint in table.constraints
            if constraint.__class__.__name__ == "UniqueConstraint"
        }

        for signature in sorted(expected_uniques - actual_uniques, key=str):
            result["model_drift"].append(
                f"missing unique constraint/index: {table_name}.{signature}"
            )

        for signature in sorted(actual_uniques - expected_uniques, key=str):
            result["model_drift"].append(
                f"unexpected unique constraint/index: {table_name}.{signature}"
            )

        actual_indexes = set(result["tables"][table_name]["indexes"])
        expected_indexes = {
            index.name for index in table.indexes if index.name
        }

        for name in sorted(expected_indexes - actual_indexes):
            result["model_drift"].append(
                f"missing index: {table_name}.{name}"
            )

        for name in sorted(actual_indexes - expected_indexes):
            result["model_drift"].append(
                f"unexpected index: {table_name}.{name}"
            )

    migrations = discover_migrations()

    result["repository_migrations"] = [
        {
            "version": item["version"],
            "checksum": item["checksum"],
            "file": item["path"].name,
        }
        for item in migrations
    ]

    result["migration_plan"] = plan(connection, migrations)

    return result


def adopt_baseline(
    engine,
    *,
    target: str,
    through: int,
    attest_versions: list[str],
    confirmation: str,
):
    if target != "staging" or os.getenv("APP_ENV", "").strip().lower() != "staging":
        raise RuntimeError("Baseline adoption is staging-only")

    migrations = discover_migrations()
    required = [
        item["version"]
        for item in migrations
        if item["number"] <= through
    ]

    if (
        not required
        or attest_versions != required
        or [int(v) for v in required] != list(range(1, through + 1))
    ):
        raise RuntimeError(
            "Attest every contiguous migration version from 001 "
            "through the requested baseline; no schema inference is allowed"
        )

    manifest = "|".join(
        f"{item['version']}:{item['checksum']}"
        for item in migrations
        if item["number"] <= through
    )
    digest = hashlib.sha256(manifest.encode()).hexdigest()

    with engine.begin() as connection:
        if connection.dialect.name != "postgresql":
            raise RuntimeError("Staging PostgreSQL is required")

        db_name = connection.exec_driver_sql(
            "SELECT current_database()"
        ).scalar_one()

        if confirmation != f"BASELINE STAGING::{db_name}::{through:03d}":
            raise RuntimeError("Typed baseline confirmation did not match")

        state = inspect_schema(connection)

        if state["ledger"] is not None:
            raise RuntimeError(
                "A migration ledger already exists; baseline adoption refused"
            )

        if state["model_drift"]:
            raise RuntimeError(
                "Model table/column drift exists; inspect and reconcile before adoption"
            )

        from backend.app.models.schema_migration import SchemaMigration

        SchemaMigration.__table__.create(connection, checkfirst=False)

        connection.execute(
            SchemaMigration.__table__.insert().values(
                version=f"baseline-{through:03d}",
                checksum=digest,
                source="baseline",
                covered_through=through,
            )
        )


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "command",
        choices=("inspect", "dry-run", "validate-baseline", "adopt-baseline"),
    )
    parser.add_argument("--target", choices=("staging",))
    parser.add_argument("--through", type=int)
    parser.add_argument(
        "--attest-versions",
        help="Comma-separated exact versions; never inferred from tables",
    )

    args = parser.parse_args(argv)

    try:
        from backend.app.database import engine
        import json

        with engine.connect() as connection:
            if connection.dialect.name != "postgresql":
                print(
                    "Inspection target is local/non-PostgreSQL; "
                    "connection URL withheld."
                )
            else:
                name = connection.exec_driver_sql(
                    "SELECT current_database()"
                ).scalar_one()
                print(
                    f"Target database: {name}; connection URL withheld."
                )

            state = inspect_schema(connection)

        print(json.dumps(state, default=str, indent=2))

        if args.command == "dry-run":
            print("Read-only migration plan; no schema changes made.")

        elif args.command == "validate-baseline":
            if state["ledger"] is not None or state["model_drift"]:
                print(
                    "Baseline validation blocked: ledger exists or "
                    "model drift was detected.",
                    file=sys.stderr,
                )
                return 2

            print(
                "Structure is model-compatible; external migration "
                "history still requires human verification."
            )

        elif args.command == "adopt-baseline":
            if not args.through or not args.attest_versions or args.target != "staging":
                raise RuntimeError(
                    "Pass --target staging, --through, "
                    "and every --attest-versions value"
                )

            with engine.connect() as connection:
                name = connection.exec_driver_sql(
                    "SELECT current_database()"
                ).scalar_one()

            typed = input(
                f"Type BASELINE STAGING::{name}::{args.through:03d}: "
            ).strip()

            adopt_baseline(
                engine,
                target=args.target,
                through=args.through,
                attest_versions=[
                    value.strip()
                    for value in args.attest_versions.split(",")
                ],
                confirmation=typed,
            )

            print(
                "Operator-attested baseline recorded. "
                "No migration SQL was executed."
            )

        return 0

    except Exception:
        print(
            "Schema operation stopped; no credentials or user records were printed.",
            file=sys.stderr,
        )
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
