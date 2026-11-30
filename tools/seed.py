import argparse
import json
import os
import secrets
import sys
from contextlib import closing
from pathlib import Path
from tempfile import NamedTemporaryFile

from bank.db import SCHEMA_PATH, connect
from bank.identity import password_digest

FIXTURE_PATH = Path(__file__).resolve().parents[1] / "fixtures" / "demo.json"


def make_password_file(path, users):
    if path.exists():
        print("Archivo privado de contraseñas existente conservado.")
        return

    passwords = {user_id: secrets.token_urlsafe(18) for user_id, _, _ in users}
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as stream:
        temporary_path = Path(stream.name)
        json.dump(passwords, stream, indent=2)

    try:
        os.link(temporary_path, path)
    except FileExistsError:
        pass
    finally:
        temporary_path.unlink()
    print("Archivo privado de contraseñas listo.")


def seed(fixtures, *, credentials=None):
    with closing(connect()) as db, db:
        db.executescript("BEGIN IMMEDIATE;\n" + SCHEMA_PATH.read_text(encoding="utf-8"))
        audit_columns = {row["name"] for row in db.execute("PRAGMA table_info(audit_events)")}
        additions = {
            "rows_returned": "INTEGER CHECK (rows_returned >= 0)",
            "version": "INTEGER CHECK (version > 0)",
            "distinct_approvals": "INTEGER CHECK (distinct_approvals >= 0)",
            "required_approvals": "INTEGER CHECK (required_approvals > 0)",
            "approved_sha256": "TEXT CHECK (approved_sha256 IS NULL OR length(approved_sha256) = 64)",
            "observed_sha256": "TEXT CHECK (observed_sha256 IS NULL OR length(observed_sha256) = 64)",
        }
        for column, declaration in additions.items():
            if column not in audit_columns:
                db.execute(f"ALTER TABLE audit_events ADD COLUMN {column} {declaration}")
        approval_columns = {row["name"] for row in db.execute("PRAGMA table_info(payroll_approvals)")}
        if "content_sha256" not in approval_columns:
            db.execute(
                "ALTER TABLE payroll_approvals ADD COLUMN content_sha256 TEXT CHECK (content_sha256 IS NULL OR length(content_sha256) = 64)"
            )
        if db.execute("SELECT 1 FROM users LIMIT 1").fetchone():
            print("Datos existentes conservados.")
            return

        if credentials is None:
            passwords = json.load(sys.stdin)
        db.execute("INSERT INTO companies(id, name) VALUES (?, ?)", fixtures["company"])

        for user_id, role, company_id in fixtures["users"]:
            if credentials is None:
                salt = secrets.token_bytes(16)
                digest = password_digest(passwords[user_id], salt)
            else:
                salt, digest = credentials[user_id]
            db.execute(
                "INSERT INTO users(id, role, company_id, password_salt, password_hash) VALUES (?, ?, ?, ?, ?)",
                (user_id, role, company_id, salt, digest),
            )

        db.executemany("INSERT INTO accounts(id, owner_id, balance_cents) VALUES (?, ?, ?)", fixtures["accounts"])
        db.executemany(
            "INSERT INTO movements(id, account_id, ts_utc, description, amount_cents) VALUES (?, ?, ?, ?, ?)",
            fixtures["movements"],
        )
        db.execute(
            "INSERT INTO transfers(id, source_id, destination_id, amount_cents, status) VALUES (?, ?, ?, ?, ?)",
            fixtures["transfer"],
        )
        db.executemany(
            "INSERT INTO payroll_batches(id, company_id, prepared_by, version, status) VALUES (?, ?, ?, ?, ?)",
            fixtures["payroll_batches"],
        )
        db.executemany(
            "INSERT INTO payroll_items(batch_id, beneficiary_id, amount_cents) VALUES (?, ?, ?)",
            fixtures["payroll_items"],
        )

    print("Datos iniciales creados.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--make-demo-passwords", type=Path)
    action.add_argument("--if-empty", action="store_true")
    args = parser.parse_args()
    fixtures = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))

    if args.make_demo_passwords:
        make_password_file(args.make_demo_passwords, fixtures["users"])
    else:
        seed(fixtures)
