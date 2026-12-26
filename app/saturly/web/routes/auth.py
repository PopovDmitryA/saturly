"""Вход: ссылка из письма и Google. Плюс привязка профиля бегуна."""

from __future__ import annotations

import secrets
from urllib.parse import urlencode

import httpx
from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import text

from ...config import settings
from ...db import session_scope
from ...services import auth as svc
from ...services.auth import current_user
from .. import templates as tpl

router = APIRouter()

GOOGLE_AUTH = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN = "https://oauth2.googleapis.com/token"
GOOGLE_USERINFO = "https://openidconnect.googleapis.com/v1/userinfo"


def _safe_next(value: str | None) -> str:
    """Только внутренние адреса: открытый редирект — классическая дыра."""
    if not value or not value.startswith("/") or value.startswith("//"):
        return "/me"
    return value


@router.get("/login")
async def login_form(request: Request, next: str | None = None, sent: bool = False):
    user = await current_user(request)
    if user:
        return RedirectResponse(_safe_next(next), status_code=303)
    return tpl.render(
        request,
        "auth/login.html",
        {
            "title": "Sign in",
            "next": _safe_next(next),
            "sent": sent,
            "google_enabled": bool(settings.google_client_id),
        },
    )


@router.post("/login/email")
async def login_email(request: Request, email: str = Form(...), next: str = Form("/me")):
    """Отправка ссылки для входа.

    В режиме разработки письма не уходят: ссылка печатается в журнал и
    показывается на странице, иначе локально не войти без почтового сервера.
    """
    email = email.strip().lower()
    token = await svc.create_magic_token(email, ip=request.client.host if request.client else None)
    link = f"{settings.base_url}/login/confirm?token={token}&next={_safe_next(next)}"

    delivered = await _send_login_email(email, link)
    if not delivered:
        print(f"[login] ссылка для {email}: {link}")

    return tpl.render(
        request,
        "auth/login.html",
        {
            "title": "Check your email",
            "sent": True,
            "email": email,
            "next": _safe_next(next),
            "dev_link": None if delivered else link,
            "google_enabled": bool(settings.google_client_id),
        },
    )


async def _send_login_email(email: str, link: str) -> bool:
    if not settings.resend_api_key:
        return False
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            resp = await client.post(
                "https://api.resend.com/emails",
                headers={"Authorization": f"Bearer {settings.resend_api_key}"},
                json={
                    "from": f"saturly <{settings.mail_from}>",
                    "to": [email],
                    "subject": "Your saturly sign-in link",
                    "html": (
                        "<p>Here is your link to sign in to saturly. "
                        "It works once and expires in 20 minutes.</p>"
                        f'<p><a href="{link}">Sign in to saturly</a></p>'
                    ),
                },
            )
            return resp.status_code < 300
    except Exception as exc:
        print(f"[login] письмо не отправлено: {exc}")
        return False


@router.get("/login/confirm")
async def login_confirm(request: Request, token: str, next: str | None = None):
    email = await svc.consume_magic_token(token)
    if email is None:
        return tpl.render(
            request,
            "auth/login.html",
            {"title": "Link expired", "error": "That link has expired or was already used.", "next": "/me"},
            status_code=400,
        )
    user_id = await svc.get_or_create_user(email, provider="email", provider_uid=email)
    sid = await svc.start_session(user_id, request.headers.get("user-agent"))
    request.session[svc.SESSION_KEY] = sid
    return RedirectResponse(_safe_next(next), status_code=303)


@router.get("/login/google")
async def login_google(request: Request, next: str | None = None):
    if not settings.google_client_id:
        return RedirectResponse("/login", status_code=303)
    state = secrets.token_urlsafe(16)
    request.session["oauth_state"] = state
    request.session["oauth_next"] = _safe_next(next)
    params = {
        "client_id": settings.google_client_id,
        "redirect_uri": f"{settings.base_url}/login/google/callback",
        "response_type": "code",
        "scope": "openid email profile",
        "state": state,
        "prompt": "select_account",
    }
    return RedirectResponse(f"{GOOGLE_AUTH}?{urlencode(params)}", status_code=303)


@router.get("/login/google/callback")
async def google_callback(request: Request, code: str | None = None, state: str | None = None):
    expected = request.session.pop("oauth_state", None)
    nxt = request.session.pop("oauth_next", "/me")
    if not code or not state or state != expected:
        return RedirectResponse("/login", status_code=303)

    async with httpx.AsyncClient(timeout=15) as client:
        token_resp = await client.post(
            GOOGLE_TOKEN,
            data={
                "code": code,
                "client_id": settings.google_client_id,
                "client_secret": settings.google_client_secret,
                "redirect_uri": f"{settings.base_url}/login/google/callback",
                "grant_type": "authorization_code",
            },
        )
        token_resp.raise_for_status()
        access = token_resp.json().get("access_token")
        info = (
            await client.get(GOOGLE_USERINFO, headers={"Authorization": f"Bearer {access}"})
        ).json()

    user_id = await svc.get_or_create_user(
        info.get("email"),
        provider="google",
        provider_uid=str(info.get("sub")),
        display_name=info.get("name"),
        avatar_url=info.get("picture"),
    )
    sid = await svc.start_session(user_id, request.headers.get("user-agent"))
    request.session[svc.SESSION_KEY] = sid

    # Не редирект, а страница с мета-обновлением: Safari на iOS иначе успевает
    # уйти по адресу раньше, чем сохранит куку сессии.
    return HTMLResponse(
        f'<!doctype html><meta charset="utf-8">'
        f'<meta http-equiv="refresh" content="0;url={nxt}">'
        f'<title>Signing in…</title><p>Signing you in…</p>'
    )


@router.get("/logout")
@router.post("/logout")
async def logout(request: Request):
    sid = request.session.pop(svc.SESSION_KEY, None)
    if sid:
        await svc.end_session(sid)
    return RedirectResponse("/", status_code=303)


@router.post("/link")
async def link_athlete(request: Request, athlete_id: str = Form(...)):
    user = await current_user(request)
    if user is None:
        return RedirectResponse("/login?next=/me", status_code=303)

    digits = "".join(c for c in athlete_id if c.isdigit())
    if not digits:
        return RedirectResponse("/me?error=bad_id", status_code=303)

    ok, message = await svc.link_athlete(user.id, int(digits))
    return RedirectResponse("/me" if ok else f"/me?error={'taken' if not ok else ''}", status_code=303)


@router.post("/unlink")
async def unlink(request: Request):
    user = await current_user(request)
    if user:
        await svc.unlink_athlete(user.id)
    return RedirectResponse("/me", status_code=303)


@router.post("/privacy/opt-out")
async def opt_out(request: Request, athlete_id: str = Form(...), email: str = Form("")):
    """Просьба убрать бегуна из публичных витрин.

    Право на возражение по GDPR: заявка исполняется сразу, а не «после
    рассмотрения» — так честнее и снимает большую часть претензий.
    """
    digits = "".join(c for c in athlete_id if c.isdigit())
    if digits:
        async with session_scope() as db:
            await db.execute(
                text(
                    "INSERT INTO athlete_optouts (athlete_id) VALUES (:a) ON CONFLICT DO NOTHING"
                ),
                {"a": int(digits)},
            )
            await db.execute(
                text(
                    """
                    INSERT INTO privacy_requests (athlete_id, email, kind, status, handled_at)
                    VALUES (:a, :e, 'opt_out', 'done', now())
                    """
                ),
                {"a": int(digits), "e": email.strip().lower() or None},
            )
            await db.execute(
                text("DELETE FROM ranking_entries WHERE athlete_id = :a"), {"a": int(digits)}
            )
            await db.commit()
    return RedirectResponse("/privacy?done=1", status_code=303)
