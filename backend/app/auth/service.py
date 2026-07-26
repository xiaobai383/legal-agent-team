"""Database-backed authentication, token rotation, rate limiting, and audit."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
import hashlib
import hmac
from uuid import UUID, uuid4

from sqlalchemy import delete, insert, select, text, update
from sqlalchemy.orm import Session as OrmSession
from sqlalchemy.orm import sessionmaker

from app.auth.security import (
    create_access_token,
    generate_csrf_token,
    generate_refresh_token,
    hash_password,
    hash_token,
    normalize_email,
    parse_refresh_token,
    verify_csrf,
    verify_password,
)
from app.config import Settings
from app.db.models import AuditEvent, LoginRateLimit, RefreshToken, User
from app.db.session import database_transaction


_DUMMY_PASSWORD_HASH = hash_password("not-a-real-user-password")


class AuthenticationError(Exception):
    def __init__(self, code: str = "invalid_credentials", status_code: int = 401):
        super().__init__(code)
        self.code = code
        self.status_code = status_code


@dataclass(frozen=True)
class UserIdentity:
    id: UUID
    tenant_id: UUID
    email: str
    display_name: str | None


@dataclass(frozen=True)
class AuthBundle:
    user: UserIdentity
    access_token: str
    refresh_token: str
    csrf_token: str


class AuthService:
    def __init__(
        self,
        settings: Settings,
        session_factory: sessionmaker[OrmSession],
    ) -> None:
        self.settings = settings
        self.session_factory = session_factory

    def login(
        self,
        email_value: str,
        password: str,
        source: str,
        *,
        now: datetime | None = None,
    ) -> AuthBundle:
        current = now or datetime.now(UTC)
        try:
            email = normalize_email(email_value)
        except ValueError:
            email = "invalid-email"
        rate_key = self._rate_limit_key(email, source)
        self._reserve_login_attempt(rate_key, current)

        user: User | None
        with database_transaction(
            self.session_factory,
            self.settings.default_tenant_id,
        ) as session:
            user = session.scalar(
                select(User).where(
                    User.tenant_id == self.settings.default_tenant_id,
                    User.email == email,
                )
            )

        encoded = user.password_hash if user is not None else _DUMMY_PASSWORD_HASH
        password_matches = verify_password(encoded, password)
        if user is None or not user.is_active or not password_matches:
            self._record_audit(
                self.settings.default_tenant_id,
                user.id if user is not None else None,
                "auth.login_failed",
                {"reason": "invalid_credentials", "rate_key": rate_key[:12]},
            )
            raise AuthenticationError()

        self._clear_rate_limit(rate_key)
        return self._issue_bundle(user, current, event_type="auth.login_succeeded")

    def refresh(
        self,
        refresh_token: str | None,
        csrf_cookie: str | None,
        csrf_header: str | None,
        *,
        now: datetime | None = None,
    ) -> AuthBundle:
        if not refresh_token or not verify_csrf(csrf_cookie, csrf_header):
            raise AuthenticationError("csrf_failed", 403)
        try:
            tenant_id, user_id = parse_refresh_token(refresh_token)
        except ValueError as exc:
            raise AuthenticationError() from exc

        current = now or datetime.now(UTC)
        token_hash = hash_token(refresh_token)
        failure: AuthenticationError | None = None
        bundle: AuthBundle | None = None
        with database_transaction(
            self.session_factory,
            tenant_id,
            user_id,
        ) as session:
            record = session.scalar(
                select(RefreshToken)
                .where(RefreshToken.token_hash == token_hash)
                .with_for_update()
            )
            user = session.scalar(
                select(User).where(User.id == user_id, User.is_active.is_(True))
            )
            if record is None or user is None:
                failure = AuthenticationError()
            elif not hmac.compare_digest(record.csrf_hash, hash_token(csrf_cookie or "")):
                self._revoke_family(session, record.family_id, current)
                self._audit_in_session(
                    session,
                    tenant_id,
                    user_id,
                    "auth.refresh_rejected",
                    {"reason": "csrf_binding"},
                )
                failure = AuthenticationError("csrf_failed", 403)
            elif record.revoked_at is not None:
                self._revoke_family(session, record.family_id, current)
                self._audit_in_session(
                    session,
                    tenant_id,
                    user_id,
                    "auth.refresh_reuse_detected",
                    {},
                )
                failure = AuthenticationError()
            elif record.expires_at <= current:
                record.revoked_at = current
                failure = AuthenticationError()
            else:
                record.revoked_at = current
                bundle = self._issue_bundle_in_session(
                    session,
                    user,
                    current,
                    family_id=record.family_id,
                    event_type="auth.refresh_succeeded",
                )

        if failure is not None:
            raise failure
        if bundle is None:
            raise AuthenticationError()
        return bundle

    def logout(
        self,
        identity: UserIdentity,
        refresh_token: str | None,
        csrf_cookie: str | None,
        csrf_header: str | None,
        *,
        now: datetime | None = None,
    ) -> None:
        if not verify_csrf(csrf_cookie, csrf_header):
            raise AuthenticationError("csrf_failed", 403)
        current = now or datetime.now(UTC)
        with database_transaction(
            self.session_factory,
            identity.tenant_id,
            identity.id,
        ) as session:
            if refresh_token:
                session.execute(
                    update(RefreshToken)
                    .where(
                        RefreshToken.token_hash == hash_token(refresh_token),
                        RefreshToken.revoked_at.is_(None),
                    )
                    .values(revoked_at=current)
                )
            self._audit_in_session(
                session,
                identity.tenant_id,
                identity.id,
                "auth.logout",
                {},
            )

    def get_user(self, identity: UserIdentity) -> UserIdentity:
        with database_transaction(
            self.session_factory,
            identity.tenant_id,
            identity.id,
        ) as session:
            user = session.scalar(
                select(User).where(User.id == identity.id, User.is_active.is_(True))
            )
            if user is None:
                raise AuthenticationError()
            return self._identity(user)

    def _issue_bundle(
        self,
        user: User,
        current: datetime,
        *,
        event_type: str,
    ) -> AuthBundle:
        with database_transaction(
            self.session_factory,
            user.tenant_id,
            user.id,
        ) as session:
            attached_user = session.get(User, user.id)
            if attached_user is None:
                raise AuthenticationError()
            return self._issue_bundle_in_session(
                session,
                attached_user,
                current,
                family_id=uuid4(),
                event_type=event_type,
            )

    def _issue_bundle_in_session(
        self,
        session: OrmSession,
        user: User,
        current: datetime,
        *,
        family_id: UUID,
        event_type: str,
    ) -> AuthBundle:
        csrf_token = generate_csrf_token()
        refresh_token = generate_refresh_token(user.tenant_id, user.id)
        session.add(
            RefreshToken(
                tenant_id=user.tenant_id,
                user_id=user.id,
                token_hash=hash_token(refresh_token),
                csrf_hash=hash_token(csrf_token),
                family_id=family_id,
                expires_at=current + timedelta(days=self.settings.refresh_token_days),
            )
        )
        self._audit_in_session(
            session,
            user.tenant_id,
            user.id,
            event_type,
            {},
        )
        access_token = create_access_token(
            tenant_id=user.tenant_id,
            user_id=user.id,
            csrf_token=csrf_token,
            secret=self.settings.jwt_secret.get_secret_value(),
            issuer=self.settings.jwt_issuer,
            audience=self.settings.jwt_audience,
            lifetime=timedelta(minutes=self.settings.access_token_minutes),
            now=current,
        )
        return AuthBundle(
            user=self._identity(user),
            access_token=access_token,
            refresh_token=refresh_token,
            csrf_token=csrf_token,
        )

    def _rate_limit_key(self, email: str, source: str) -> str:
        secret = self.settings.jwt_secret.get_secret_value().encode("utf-8")
        payload = f"{self.settings.default_tenant_id}:{email}:{source}".encode("utf-8")
        return hmac.new(secret, payload, hashlib.sha256).hexdigest()

    def _reserve_login_attempt(self, key_hash: str, current: datetime) -> None:
        window_cutoff = current - timedelta(minutes=self.settings.login_window_minutes)
        new_blocked_until = current + timedelta(
            minutes=self.settings.login_block_minutes
        )
        statement = text(
            "INSERT INTO login_rate_limits "
            "(key_hash, window_started_at, attempt_count, blocked_until, updated_at) "
            "VALUES (:key_hash, :current, 1, NULL, :current) "
            "ON CONFLICT (key_hash) DO UPDATE SET "
            "window_started_at = CASE "
            "WHEN login_rate_limits.blocked_until > :current "
            "THEN login_rate_limits.window_started_at "
            "WHEN login_rate_limits.blocked_until IS NOT NULL "
            "OR login_rate_limits.window_started_at <= :window_cutoff "
            "THEN :current ELSE login_rate_limits.window_started_at END, "
            "attempt_count = CASE "
            "WHEN login_rate_limits.blocked_until > :current THEN :max_failures + 1 "
            "WHEN login_rate_limits.blocked_until IS NOT NULL "
            "OR login_rate_limits.window_started_at <= :window_cutoff THEN 1 "
            "ELSE login_rate_limits.attempt_count + 1 END, "
            "blocked_until = CASE "
            "WHEN login_rate_limits.blocked_until > :current "
            "THEN login_rate_limits.blocked_until "
            "WHEN login_rate_limits.blocked_until IS NOT NULL "
            "OR login_rate_limits.window_started_at <= :window_cutoff "
            "THEN CASE WHEN :max_failures <= 1 THEN :new_blocked_until ELSE NULL END "
            "WHEN login_rate_limits.attempt_count + 1 >= :max_failures "
            "THEN :new_blocked_until ELSE NULL END, "
            "updated_at = :current "
            "RETURNING attempt_count"
        )
        with self.session_factory() as session, session.begin():
            attempt_count = session.scalar(
                statement,
                {
                    "key_hash": key_hash,
                    "current": current,
                    "window_cutoff": window_cutoff,
                    "max_failures": self.settings.login_max_failures,
                    "new_blocked_until": new_blocked_until,
                },
            )
        if attempt_count is None or attempt_count > self.settings.login_max_failures:
            raise AuthenticationError("rate_limited", 429)

    def _clear_rate_limit(self, key_hash: str) -> None:
        with self.session_factory() as session, session.begin():
            session.execute(
                delete(LoginRateLimit).where(LoginRateLimit.key_hash == key_hash)
            )

    def _record_audit(
        self,
        tenant_id: UUID,
        user_id: UUID | None,
        event_type: str,
        event_data: dict[str, object],
    ) -> None:
        with database_transaction(
            self.session_factory,
            tenant_id,
            user_id,
        ) as session:
            self._audit_in_session(
                session,
                tenant_id,
                user_id,
                event_type,
                event_data,
            )

    @staticmethod
    def _audit_in_session(
        session: OrmSession,
        tenant_id: UUID,
        user_id: UUID | None,
        event_type: str,
        event_data: dict[str, object],
    ) -> None:
        if user_id is None:
            # Anonymous audit rows are intentionally not selectable, so avoid
            # ORM implicit RETURNING, which would invoke the SELECT RLS policy.
            session.execute(
                insert(AuditEvent)
                .values(
                    tenant_id=tenant_id,
                    user_id=None,
                    event_type=event_type,
                    event_data=event_data,
                )
                .inline()
            )
            return
        session.add(
            AuditEvent(
                tenant_id=tenant_id,
                user_id=user_id,
                event_type=event_type,
                event_data=event_data,
            )
        )

    @staticmethod
    def _revoke_family(session: OrmSession, family_id: UUID, current: datetime) -> None:
        session.execute(
            update(RefreshToken)
            .where(
                RefreshToken.family_id == family_id,
                RefreshToken.revoked_at.is_(None),
            )
            .values(revoked_at=current)
        )

    @staticmethod
    def _identity(user: User) -> UserIdentity:
        return UserIdentity(
            id=user.id,
            tenant_id=user.tenant_id,
            email=user.email,
            display_name=user.display_name,
        )
