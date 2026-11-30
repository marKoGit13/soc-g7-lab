import argparse
from contextlib import closing

from pyotp import random_base32

from bank.db import connect


def main():
    parser = argparse.ArgumentParser(description="Configurar TOTP de un cliente del laboratorio.")
    parser.add_argument("user_id")
    args = parser.parse_args()

    with closing(connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        customer = db.execute("SELECT 1 FROM users WHERE id = ? AND role = 'cliente'", (args.user_id,)).fetchone()
        if not customer:
            parser.error("el usuario debe ser un cliente de laboratorio")
        existing = db.execute("SELECT secret FROM totp_credentials WHERE user_id = ?", (args.user_id,)).fetchone()
        secret = existing["secret"] if existing else random_base32()
        if not existing:
            db.execute("INSERT INTO totp_credentials(user_id, secret) VALUES (?, ?)", (args.user_id, secret))

    print(secret)


if __name__ == "__main__":
    main()
