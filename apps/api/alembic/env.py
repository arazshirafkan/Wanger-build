from sqlalchemy import engine_from_config, pool

from alembic import context
from wanger.core.config import get_settings
from wanger.models import Base

config = context.config
url = config.get_main_option("sqlalchemy.url") or get_settings().database_url

connectable = engine_from_config({"sqlalchemy.url": url}, poolclass=pool.NullPool)
with connectable.connect() as connection:
    context.configure(connection=connection, target_metadata=Base.metadata, compare_type=True,
                      transaction_per_migration=True)
    with context.begin_transaction():
        context.run_migrations()
