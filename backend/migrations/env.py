from alembic import context

from app import models  # also registers the tables on Base.metadata
from app.database import Base, engine


def render_item(type_, obj, autogen_context):
    """Migrations are frozen, so they must not import types from the app."""
    if type_ == "type" and isinstance(obj, models.UTCDateTime):
        return "sa.DateTime(timezone=True)"
    return False


def run(connection) -> None:
    context.configure(
        connection=connection,
        target_metadata=Base.metadata,
        render_item=render_item,
        render_as_batch=connection.dialect.name == "sqlite",  # SQLite cannot ALTER most things in place
    )
    with context.begin_transaction():
        context.run_migrations()


shared = context.config.attributes.get("connection")
if shared is not None:
    run(shared)
else:
    with engine.connect() as conn:
        run(conn)
