from contextlib import closing
from hashlib import scrypt
from hmac import compare_digest

from bank.db import connect



def password_digest(password, salt):
    return scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=2**15,
        r=8,
        p=3,
        maxmem=64 * 1024**2,
        dklen=32,
    )


def authenticate(user_id, password):
    if not password or len(password) > 256 or len(user_id) > 32:
        return None

    with closing(connect()) as db:
        row = db.execute(
            "SELECT id, role, password_salt, password_hash FROM users WHERE id = ?",
            (user_id.strip().upper(),),
        ).fetchone()

    salt, expected = (row["password_salt"], row["password_hash"]) if row else (bytes(16), bytes(32))
    valid = compare_digest(password_digest(password, salt), expected)
    if row and valid:
        return row["id"], row["role"]
    return None
