import os
from alembic import context
from storage import engine, metadata

url = os.environ["RELAY_DATABASE_URL"]
if not url.startswith("postgresql"):
    raise ValueError("Expected RELAY_DATABASE_URL for a dedicated PostgreSQL database")
with engine(url).connect() as connection:
    context.configure(connection=connection, target_metadata=metadata)
    with context.begin_transaction():
        context.run_migrations()
