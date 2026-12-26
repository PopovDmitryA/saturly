"""Учётные записи: вход по ссылке из письма, Google, привязка профиля бегуна.

Сессии живут в своей базе, а не только в Redis: сайт должен подниматься и
работать без Redis, кеш — это ускорение, а не условие работы.
"""

from __future__ import annotations

import hashlib
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from fastapi import Request
from sqlalchemy import text

from ..db import session_scope

SESSION_KEY = "sid"
TOKEN_TTL = timedelta(minutes=20)
SESSION_TTL = timedelta(days=30)


@dataclass(slots=True)
class User:
    id: int
    email: str | None
    display_name: str | None
    avatar_url: str | None
    locale: str
    is_admin: bool
    home_slug: str | None
    athlete_id: int | None = None
    verified_by: str | None = None

    @property
    def is_verified(self) -> bool:
        return self.verified_by == "strava"

    @property
    def short_name(self) -> str:
        if self.display_name:
            return self.display_name.split()[0]
        return (self.email or "").split("@")[0] or "you"


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


async def create_magic_token(email: str, ip: str | None = None) -> str:
    token = secrets.token_urlsafe(32)
    async with session_scope() as db:
        await db.execute(
            text(
                """
                INSERT INTO magic_tokens (token_hash, email, expires_at, ip)
                VALUES (:h, :e, :exp, :ip)
                """
            ),
            {
                "h": _hash(token),
                "e": email.strip().lower(),
                "exp": datetime.now(UTC) + TOKEN_TTL,
                "ip": ip,
            },
        )
        await db.commit()
    return token


async def consume_magic_token(token: str) -> str | None:
    """Одноразовость: помечаем использованным в том же запросе, что и читаем."""
    async with session_scope() as db:
        row = (
            await db.execute(
                text(
                    """
                    UPDATE magic_tokens
                       SET used_at = now()
                     WHERE token_hash = :h AND used_at IS NULL AND expires_at > now()
                    RETURNING email
                    """
                ),
                {"h": _hash(token)},
            )
        ).first()
        await db.commit()
    return row[0] if row else None


async def get_or_create_user(
    email: str | None,
    *,
    provider: str,
    provider_uid: str,
    display_name: str | None = None,
    avatar_url: str | None = None,
) -> int:
    email = (email or "").strip().lower() or None
    async with session_scope() as db:
        row = (
            await db.execute(
                text("SELECT user_id FROM auth_identities WHERE provider = :p AND provider_uid = :u"),
                {"p": provider, "u": provider_uid},
            )
        ).first()
        if row:
            user_id = row[0]
        else:
            existing = None
            if email:
                existing = (
                    await db.execute(text("SELECT id FROM users WHERE email = :e"), {"e": email})
                ).first()
            if existing:
                user_id = existing[0]
            else:
                user_id = (
                    await db.execute(
                        text(
                            """
                            INSERT INTO users (email, display_name, avatar_url)
                            VALUES (:e, :n, :a) RETURNING id
                            """
                        ),
                        {"e": email, "n": display_name, "a": avatar_url},
                    )
                ).scalar_one()
            await db.execute(
                text(
                    """
                    INSERT INTO auth_identities (user_id, provider, provider_uid, email)
                    VALUES (:uid, :p, :u, :e)
                    ON CONFLICT (provider, provider_uid) DO NOTHING
                    """
                ),
                {"uid": user_id, "p": provider, "u": provider_uid, "e": email},
            )
        if display_name or avatar_url:
            await db.execute(
                text(
                    """
                    UPDATE users
                       SET display_name = COALESCE(display_name, :n),
                           avatar_url = COALESCE(:a, avatar_url),
                           last_seen_at = now()
                     WHERE id = :uid
                    """
                ),
                {"n": display_name, "a": avatar_url, "uid": user_id},
            )
        await db.commit()
    return user_id


async def start_session(user_id: int, user_agent: str | None = None) -> str:
    sid = secrets.token_urlsafe(32)
    async with session_scope() as db:
        await db.execute(
            text(
                """
                INSERT INTO sessions (id, user_id, expires_at, user_agent)
                VALUES (:sid, :uid, :exp, :ua)
                """
            ),
            {
                "sid": sid,
                "uid": user_id,
                "exp": datetime.now(UTC) + SESSION_TTL,
                "ua": (user_agent or "")[:400],
            },
        )
        await db.commit()
    return sid


async def end_session(sid: str) -> None:
    async with session_scope() as db:
        await db.execute(text("DELETE FROM sessions WHERE id = :sid"), {"sid": sid})
        await db.commit()


async def load_user(sid: str | None) -> User | None:
    if not sid:
        return None
    async with session_scope() as db:
        row = (
            await db.execute(
                text(
                    """
                    SELECT u.id, u.email, u.display_name, u.avatar_url, u.locale, u.is_admin, u.home_slug,
                           l.athlete_id, l.verified_by
                    FROM sessions s
                    JOIN users u ON u.id = s.user_id
                    LEFT JOIN athlete_links l ON l.user_id = u.id
                    WHERE s.id = :sid AND s.expires_at > now()
                    """
                ),
                {"sid": sid},
            )
        ).mappings().first()
        if row is None:
            return None
        # Скользящее продление: активный человек не должен разлогиниваться.
        await db.execute(
            text("UPDATE sessions SET expires_at = :exp WHERE id = :sid"),
            {"exp": datetime.now(UTC) + SESSION_TTL, "sid": sid},
        )
        await db.commit()
    return User(
        id=row["id"],
        email=row["email"],
        display_name=row["display_name"],
        avatar_url=row["avatar_url"],
        locale=row["locale"],
        is_admin=row["is_admin"],
        home_slug=row["home_slug"],
        athlete_id=row["athlete_id"],
        verified_by=row["verified_by"],
    )


async def current_user(request: Request) -> User | None:
    """Пользователь текущего запроса. Кладём в request.state, чтобы шаблоны
    и вложенные вызовы не дёргали базу повторно."""
    cached = getattr(request.state, "user", None)
    if cached is not None:
        return cached
    user = await load_user(request.session.get(SESSION_KEY))
    request.state.user = user
    return user


async def link_athlete(user_id: int, athlete_id: int, verified_by: str = "claimed") -> tuple[bool, str]:
    """Привязать профиль бегуна. Один профиль — один аккаунт."""
    async with session_scope() as db:
        taken = (
            await db.execute(
                text("SELECT user_id FROM athlete_links WHERE athlete_id = :aid"),
                {"aid": athlete_id},
            )
        ).first()
        if taken and taken[0] != user_id:
            return False, "This athlete profile is already linked to another account."
        await db.execute(
            text(
                """
                INSERT INTO athlete_links (user_id, athlete_id, verified_by, verified_at)
                VALUES (:uid, :aid, :v, CASE WHEN :v = 'claimed' THEN NULL ELSE now() END)
                ON CONFLICT (user_id) DO UPDATE
                   SET athlete_id = EXCLUDED.athlete_id,
                       verified_by = EXCLUDED.verified_by,
                       verified_at = EXCLUDED.verified_at
                """
            ),
            {"uid": user_id, "aid": athlete_id, "v": verified_by},
        )
        await db.commit()
    return True, "Linked."


async def unlink_athlete(user_id: int) -> None:
    async with session_scope() as db:
        await db.execute(text("DELETE FROM athlete_links WHERE user_id = :uid"), {"uid": user_id})
        await db.commit()


async def set_home(user_id: int, slug: str | None) -> None:
    async with session_scope() as db:
        await db.execute(
            text("UPDATE users SET home_slug = :s WHERE id = :uid"), {"s": slug, "uid": user_id}
        )
        await db.commit()


def login_url(request: Request) -> str:
    nxt = request.url.path
    return f"/login?next={nxt}" if nxt and nxt != "/" else "/login"
