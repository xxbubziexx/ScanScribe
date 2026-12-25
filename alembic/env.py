import logging
from logging.config import fileConfig

from sqlalchemy import engine_from_config
from sqlalchemy import pool
from sqlalchemy import text

from alembic import context

from app.database import Base
from app.db_backup import infer_legacy_alembic_revision_from_connection
from app.models import (  # noqa: F401
    User,
    LogEntry,
    ReprocessJob,
    HourSummary,
    Monitor,
    Event,
    EventTranscriptLink,
    PipelineDebugLog,
    SpanStore,
    EntityObservation,
    SystemSetting,
)
from app.config import get_settings

# this is the Alembic Config object, which provides
# access to the values within the .ini file in use.
config = context.config

# Interpret the config file for Python logging.
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# Set dynamic SQLite URL from scanscribe settings
settings = get_settings()
config.set_main_option("sqlalchemy.url", f"sqlite:///{settings.db_path}")

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode."""
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        render_as_batch=True,
    )

    with context.begin_transaction():
        context.run_migrations()


logger = logging.getLogger("alembic.env")


def _bootstrap_unstamped_legacy_version(connection) -> None:
    """Seed alembic_version when upgrading a pre-Alembic DB with an empty/missing version table.

    This handles both legacy DBs created via Base.metadata.create_all() and DBs left
    with an empty 0-row alembic_version table after a previously failed migration attempt.
    """
    cmd_opts = getattr(config, "cmd_opts", None)
    cmd_tuple = getattr(cmd_opts, "cmd", None)
    cmd_name = getattr(cmd_tuple[0], "__name__", None) if isinstance(cmd_tuple, tuple) and cmd_tuple else None
    if cmd_name not in (None, "upgrade"):
        return

    tables = {
        str(row[0])
        for row in connection.execute(
            text("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%';")
        ).fetchall()
    }
    if "log_entries" not in tables:
        return

    if "alembic_version" in tables:
        count = connection.execute(text("SELECT COUNT(*) FROM alembic_version;")).scalar() or 0
        if count > 0:
            return

    inferred_rev = infer_legacy_alembic_revision_from_connection(connection)
    if not inferred_rev:
        return

    logger.info(
        "Unstamped legacy ScanScribe database detected; seeding alembic_version with '%s' before upgrade.",
        inferred_rev,
    )
    connection.execute(
        text(
            "CREATE TABLE IF NOT EXISTS alembic_version ("
            "version_num VARCHAR(32) NOT NULL, "
            "CONSTRAINT alembic_version_pkc PRIMARY KEY (version_num))"
        )
    )
    connection.execute(
        text("INSERT INTO alembic_version (version_num) VALUES (:rev)"),
        {"rev": inferred_rev},
    )
    connection.commit()


def run_migrations_online() -> None:
    """Run migrations in 'online' mode."""
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    with connectable.connect() as bootstrap_conn:
        _bootstrap_unstamped_legacy_version(bootstrap_conn)

    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            render_as_batch=True,
        )

        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
