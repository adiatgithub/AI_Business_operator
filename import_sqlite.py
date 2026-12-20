"""Offline, one-way copy into an empty Relay PostgreSQL database."""
import os
from pathlib import Path
import sqlite3
from contextlib import closing

import sqlalchemy as sa
from storage import engine, initialize, leads, mail, workspaces


def migrate(source, url):
    if not url.startswith("postgresql"):
        raise ValueError("Set RELAY_DATABASE_URL to a dedicated PostgreSQL database")
    initialize(url)
    with closing(sqlite3.connect(Path(source).resolve().as_uri() + "?mode=ro", uri=True)) as old:
        old.row_factory = sqlite3.Row
        old.execute("BEGIN")
        contacts = [dict(r) for r in old.execute("SELECT * FROM leads ORDER BY id")]
        messages = [dict(r) for r in old.execute("SELECT * FROM mail ORDER BY id")]
    with engine(url).begin() as db:
        db.execute(sa.text("LOCK TABLE workspaces, leads, mail IN ACCESS EXCLUSIVE MODE"))
        space = db.scalar(sa.select(workspaces.c.id).where(
            workspaces.c.owner == "operator", workspaces.c.name == "My business"))
        if not space or db.scalar(sa.select(leads.c.id).limit(1)) or db.scalar(sa.select(mail.c.id).limit(1)):
            raise ValueError("Import requires an empty database with the initial operator workspace")
        for row in contacts:
            row["workspace_id"] = space
        for table, records in [(leads, contacts), (mail, messages)]:
            if records:
                db.execute(table.insert(), records)
                next_id = max(1, records[-1]["id"] + 1)
                db.execute(sa.text(f"ALTER SEQUENCE {table.name}_id_seq RESTART WITH {next_id}"))
            copied = [dict(row) for row in db.execute(sa.select(table).order_by(table.c.id)).mappings()]
            if copied != records:
                raise ValueError(f"{table.name} verification failed. Rolling back.")
    return len(contacts), len(messages)


if __name__ == "__main__":
    counts = migrate(os.getenv("CRM_DB", "operator.db"), os.environ["RELAY_DATABASE_URL"])
    print("Verified every field:", counts[0], "leads and", counts[1], "messages. Worker was not started.")
