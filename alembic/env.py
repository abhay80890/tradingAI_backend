"""
Alembic Environment Configuration for FinPilot AI.

This file dynamically:
1. Connects to PostgreSQL using settings.DATABASE_URL from core.config
2. Detects schema changes across all SQLAlchemy models for autogenerate
"""
from logging.config import fileConfig
from sqlalchemy import engine_from_config, pool
from alembic import context

# --- Step 1: Import centralized settings & Base model ---
from core.config import settings
from core.database import Base
import models  # Triggers models/__init__.py which imports all model classes

# --- Step 2: Standard Alembic setup ---
config = context.config

# Inject dynamic database connection URI from our centralized Settings
config.set_main_option("sqlalchemy.url", settings.DATABASE_URL)

# Interpret the config file for Python logging.
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# --- Step 3: Target metadata for autogenerate migrations ---
target_metadata = Base.metadata


def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode."""
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Run migrations in 'online' mode."""
    configuration = config.get_section(config.config_ini_section, {})
    configuration["sqlalchemy.url"] = settings.DATABASE_URL

    connectable = engine_from_config(
        configuration,
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata
        )

        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
