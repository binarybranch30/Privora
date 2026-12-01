from alembic import context
from sqlalchemy import create_engine

from privora.db import Base, database_url
from privora import events, live_models, models, notices, planning, tokens  # noqa: F401  (register tables on Base.metadata)

url = context.config.attributes.get("database_url") or database_url()

if context.is_offline_mode():
    context.configure(url=url, target_metadata=Base.metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()
else:
    with create_engine(url).connect() as connection:
        context.configure(connection=connection, target_metadata=Base.metadata)
        with context.begin_transaction():
            context.run_migrations()
