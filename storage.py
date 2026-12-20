"""Relay storage. Existing SQLite files remain single-workspace and unchanged."""
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path

import sqlalchemy as sa
from sqlalchemy.pool import NullPool

metadata = sa.MetaData()
workspaces = sa.Table("workspaces", metadata,
    sa.Column("id", sa.Integer, primary_key=True),
    sa.Column("owner", sa.Text, nullable=False),
    sa.Column("name", sa.Text, nullable=False),
    sa.UniqueConstraint("owner", "name"))


def tables(shared):
    schema = metadata if shared else sa.MetaData()
    scope = [sa.Column("workspace_id", sa.ForeignKey("workspaces.id"), nullable=False)] if shared else []
    keys = ["workspace_id"] if shared else []
    leads = sa.Table("leads", schema,
        sa.Column("id", sa.Integer, primary_key=True),
        *scope,
        sa.Column("name", sa.Text), sa.Column("email", sa.Text, nullable=False),
        sa.Column("message", sa.Text), sa.Column("budget", sa.BigInteger),
        sa.Column("days", sa.Integer), sa.Column("consent", sa.Integer),
        sa.Column("intent", sa.Text), sa.Column("stage", sa.Text),
        sa.Column("token", sa.Text, unique=True, nullable=False),
        sa.Column("created", sa.BigInteger), sa.Column("slot", sa.Text),
        sa.UniqueConstraint(*keys, "email"), sa.UniqueConstraint(*keys, "slot"))
    mail = sa.Table("mail", schema,
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("lead", sa.ForeignKey("leads.id"), nullable=False),
        sa.Column("kind", sa.Text), sa.Column("due", sa.BigInteger),
        sa.Column("status", sa.Text, server_default="pending"),
        sa.Column("attempts", sa.Integer, server_default="0"),
        sa.Column("body", sa.Text), sa.Column("channel", sa.Text),
        sa.UniqueConstraint("lead", "kind"))
    return leads, mail


leads, mail = tables(True)
legacy = tables(False)


@lru_cache(maxsize=16)
def engine(target):
    if target.startswith("postgresql"):
        url = sa.engine.make_url(target).set(drivername="postgresql+psycopg")
        return sa.create_engine(url, pool_pre_ping=True, hide_parameters=True)
    if "://" in target:
        raise ValueError("Use a PostgreSQL URL or local SQLite filename")
    url = sa.URL.create("sqlite", database=str(Path(target).resolve()))
    return sa.create_engine(url, poolclass=NullPool, connect_args={"timeout": 15})


def initialize(target):
    db = engine(target)
    if db.dialect.name == "sqlite":
        legacy[0].metadata.create_all(db)
    else:
        with db.connect() as conn:
            if conn.scalar(sa.text("SELECT version_num FROM alembic_version")) != "0001":
                raise RuntimeError("Run alembic upgrade head before starting Relay")


@contextmanager
def transaction(target, write):
    db = engine(target)
    with db.begin() as conn:
        if db.dialect.name == "sqlite":
            if write:
                conn.exec_driver_sql("BEGIN IMMEDIATE")
            yield conn, *legacy
        else:
            yield conn, leads, mail
