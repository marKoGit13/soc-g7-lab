import json
from contextlib import closing
from pathlib import Path
from sqlite3 import Error as DatabaseError
from tempfile import TemporaryDirectory

from bank.db import connect, database_scope
from tools.seed import FIXTURE_PATH, seed


def prepare_demo():
    """Provision fresh fixture records with the existing demo account credentials."""
    fixtures = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
    with database_scope(None), closing(connect()) as source, source:
        source.execute("BEGIN")
        credentials = {
            row["id"]: (row["password_salt"], row["password_hash"])
            for row in source.execute("SELECT id, password_salt, password_hash FROM users")
        }
        totp = {
            row["user_id"]: row["secret"]
            for row in source.execute("SELECT user_id, secret FROM totp_credentials")
        }

    workspace = TemporaryDirectory(prefix="soc-g7-demo-")
    try:
        database = Path(workspace.name) / "soc.sqlite3"
        with database_scope(database):
            seed(fixtures, credentials=credentials)
            with closing(connect()) as demo, demo:
                demo.execute("BEGIN IMMEDIATE")
                demo.executemany(
                    "INSERT INTO totp_credentials (user_id, secret) VALUES (?, ?)",
                    [(user, totp[user]) for user, _, _ in fixtures["users"] if user in totp],
                )
    except (OSError, DatabaseError, ValueError, KeyError):
        workspace.cleanup()
        raise
    return workspace
