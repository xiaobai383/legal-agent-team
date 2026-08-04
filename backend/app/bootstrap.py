"""Idempotently create the first tenant administrator with the owner role."""

from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import text

from app.auth.security import hash_password, normalize_email
from app.config import Settings, get_settings
from app.db.session import create_database_engine


@dataclass(frozen=True)
class BootstrapResult:
    tenant_id: UUID
    user_id: UUID
    tenant_created: bool
    user_created: bool


def bootstrap_admin(settings: Settings | None = None) -> BootstrapResult:
    resolved = settings or get_settings()
    if not resolved.migration_database_url:
        raise RuntimeError("The bootstrap service requires the migration database URL")
    if resolved.bootstrap_admin_password is None:
        raise RuntimeError("The bootstrap administrator password is required")

    password = resolved.bootstrap_admin_password.get_secret_value()
    if len(password) < 12:
        raise RuntimeError("The bootstrap administrator password must be at least 12 characters")

    email = normalize_email(resolved.bootstrap_admin_email)
    engine = create_database_engine(resolved.migration_database_url)
    try:
        with engine.begin() as connection:
            connection.execute(
                text("SELECT set_config('app.tenant_id', :value, true)"),
                {"value": str(resolved.default_tenant_id)},
            )
            connection.execute(
                text("SELECT set_config('app.user_id', '', true)")
            )
            tenant_id = connection.scalar(
                text("SELECT id FROM tenants WHERE id = :tenant_id"),
                {"tenant_id": resolved.default_tenant_id},
            )
            tenant_created = tenant_id is None
            if tenant_created:
                tenant_id = connection.scalar(
                    text(
                        "INSERT INTO tenants (id, name) VALUES (:tenant_id, :name) "
                        "RETURNING id"
                    ),
                    {
                        "tenant_id": resolved.default_tenant_id,
                        "name": resolved.bootstrap_tenant_name,
                    },
                )

            user_id = connection.scalar(
                text(
                    "SELECT id FROM users "
                    "WHERE tenant_id = :tenant_id AND email = :email"
                ),
                {"tenant_id": tenant_id, "email": email},
            )
            user_created = user_id is None
            if user_created:
                user_id = connection.scalar(
                    text(
                        "INSERT INTO users "
                        "(tenant_id, email, password_hash, display_name, is_active, is_admin) "
                        "VALUES (:tenant_id, :email, :password_hash, :display_name, true, true) "
                        "RETURNING id"
                    ),
                    {
                        "tenant_id": tenant_id,
                        "email": email,
                        "password_hash": hash_password(password),
                        "display_name": resolved.bootstrap_admin_display_name,
                    },
                )

        return BootstrapResult(
            tenant_id=UUID(str(tenant_id)),
            user_id=UUID(str(user_id)),
            tenant_created=tenant_created,
            user_created=user_created,
        )
    finally:
        engine.dispose()


def main() -> None:
    result = bootstrap_admin()
    print(
        "Administrator bootstrap complete "
        f"(tenant_created={result.tenant_created}, user_created={result.user_created})."
    )


if __name__ == "__main__":
    main()
