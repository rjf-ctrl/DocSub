from datetime import UTC, datetime

from alembic.config import Config
from sqlalchemy import create_engine, text

from alembic import command


def test_account_migration_upgrade_downgrade_preserves_rows(tmp_path):
    db_path = tmp_path / "migration.db"
    engine = create_engine(f"sqlite:///{db_path}")
    config = Config("alembic.ini")
    config.set_main_option("sqlalchemy.url", f"sqlite:///{db_path}")

    command.upgrade(config, "39896fd15fca")
    now = datetime(2026, 12, 17, tzinfo=UTC).replace(tzinfo=None).isoformat(" ")
    with engine.begin() as connection:
        connection.execute(
            text(
                """
                INSERT INTO users
                    (username, password_hash, role, is_active, created_at)
                VALUES (:username, :password_hash, :role, 1, :created_at)
                """
            ),
            {
                "username": "reception",
                "password_hash": "hash",
                "role": "reception",
                "created_at": now,
            },
        )
        connection.execute(
            text(
                """
                INSERT INTO devices
                    (name, token_hash, created_at, revoked_at)
                VALUES ('doctor', 'hash', :created_at, NULL)
                """
            ),
            {"created_at": now},
        )
        connection.execute(
            text(
                """
                INSERT INTO audit_log
                    (user_id, entity, entity_id, action, at)
                VALUES (1, 'user', '1', 'user_create', :created_at)
                """
            ),
            {"created_at": now},
        )
        connection.execute(
            text(
                """
                INSERT INTO queue_entries
                    (id, request_id, token_no, queue_date, name,
                     is_first_visit, status, created_by, created_at, rev)
                VALUES
                    ('entry-1', 'request-1', 1, '2026-12-17', 'Asha',
                     1, 'waiting', 1, :created_at, 1)
                """
            ),
            {"created_at": now},
        )

    command.upgrade(config, "7d4c2b1a9e83")
    with engine.connect() as connection:
        assert connection.scalar(text("SELECT COUNT(*) FROM users")) == 1
        assert connection.scalar(text("SELECT COUNT(*) FROM devices")) == 1
        assert connection.scalar(text("SELECT COUNT(*) FROM audit_log")) == 1
        assert connection.scalar(text("SELECT COUNT(*) FROM queue_entries")) == 1
        assert connection.scalar(text("SELECT COUNT(*) FROM desk_settings")) == 1
        settings = connection.execute(
            text("SELECT hospital_id, hospital_name FROM desk_settings WHERE id = 1")
        ).one()
        assert settings.hospital_id
        assert settings.hospital_name

    command.downgrade(config, "39896fd15fca")
    with engine.connect() as connection:
        assert connection.scalar(text("SELECT COUNT(*) FROM users")) == 1
        assert connection.scalar(text("SELECT COUNT(*) FROM devices")) == 1
        assert connection.scalar(text("SELECT COUNT(*) FROM audit_log")) == 1
        assert connection.scalar(text("SELECT COUNT(*) FROM queue_entries")) == 1
        assert "desk_settings" not in {
            row[0] for row in connection.execute(text("SELECT name FROM sqlite_master"))
        }
    engine.dispose()
