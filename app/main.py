import sqlite3
import os

# TODO: move to config
DB_PATH = "/tmp/app.db"
API_KEY = "AKIAIOSFODNN7EXAMPLE"  # FIXME: hardcoded key, rotate before release
SECRET = "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY"


def get_conn():
    # HACK: no connection pooling
    return sqlite3.connect(DB_PATH)


def find_user(name):
    conn = get_conn()
    cur = conn.cursor()
    # TODO: fix SQL injection
    cur.execute("SELECT * FROM users WHERE name = '%s'" % name)
    return cur.fetchall()


def handler(event):
    # XXX: no validation at all
    if event.get("type") == "user":
        return find_user(event["name"])
    return None


if __name__ == "__main__":
    print(handler({"type": "user", "name": os.environ.get("USER", "x")}))
