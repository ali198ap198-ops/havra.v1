"""Signing in, refreshing the session, signing out, changing password or
address, and choosing a new password after forgetting it."""

from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Cookie, Depends, HTTPException, Request, Response, status
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.core.client_ip import client_ip
from app.core.config import settings
from app.database import get_db
from app.security import verification_service
from app.security.dependencies import CurrentUser, get_current_user
from app.security.models import UserDB
from app.security.schemas import (
    CodeSentResponse,
    EmailChangeConfirmRequest,
    EmailChangeRequest,
    LoginRequest,
    OwnAccountResponse,
    PasswordChangeRequest,
    PasswordRecoveryConfirmRequest,
    PasswordRecoveryRequest,
    TokenResponse,
    password_problem,
)
from app.security.session_service import (
    IssuedSession,
    LoginFailed,
    LoginThrottled,
    RefreshFailed,
    normalize_email,
    session_service,
)
from app.security.user_service import user_service
from app.security.verification_service import CodeInvalid, CodeThrottled, EmailTaken
from app.workshop import mail


router = APIRouter(prefix="/auth", tags=["Auth"])

REFRESH_COOKIE = "faltkoll_refresh"
WRONG_CREDENTIALS = "Felaktig e-postadress eller lösenord."
TOO_MANY_LOGINS = "För många misslyckade inloggningar. Försök igen om en stund."
WRONG_PASSWORD = "Nuvarande lösenord stämmer inte."
WRONG_CODE = "Koden stämmer inte eller har gått ut. Kontrollera den eller be om en ny."
EMAIL_TAKEN = "Adressen används redan av ett annat konto."
EMAIL_OFF = "Servern kan inte skicka e-post. Be den som är administratör hos er om hjälp."
SESSION_ENDED = "Sessionen har gått ut. Logga in igen."


def _cookie_path() -> str:
    # Only sent to the auth endpoints, not with every API call.
    return f"{settings.API_ROOT_PATH.rstrip('/')}/auth"


def _start(response: Response, issued: IssuedSession) -> TokenResponse:
    response.set_cookie(
        REFRESH_COOKIE,
        issued.refresh_token,
        max_age=settings.REFRESH_TOKEN_DAYS * 24 * 3600,
        path=_cookie_path(),
        secure=settings.COOKIE_SECURE,
        httponly=True,
        samesite="strict",
    )
    response.headers["Cache-Control"] = "no-store"
    return TokenResponse(
        access_token=issued.access_token,
        expires_in=settings.ACCESS_TOKEN_MINUTES * 60,
    )


def _end(response: Response) -> None:
    response.delete_cookie(
        REFRESH_COOKIE,
        path=_cookie_path(),
        secure=settings.COOKIE_SECURE,
        httponly=True,
        samesite="strict",
    )


def _too_many(detail: str, retry_after_seconds: int) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        detail=detail,
        headers={"Retry-After": str(retry_after_seconds)},
    )


def _too_many_codes(error: CodeThrottled) -> HTTPException:
    return _too_many("Du har bett om för många koder. Försök igen om en stund.", error.retry_after_seconds)


def _require_mail() -> str:
    """How mail is sent; 503 when it is off, before anything is looked up."""
    mode = mail.mode()
    if mode == "off":
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=EMAIL_OFF)
    return mode


def _own_account(db: Session, current_user: CurrentUser) -> UserDB:
    user = user_service.get_user_by_id(db, UUID(current_user.user_id))
    if user is None:
        raise HTTPException(status_code=404, detail="Användaren hittades inte.")
    return user


@router.post("/login", response_model=TokenResponse)
def login(
    data: LoginRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
):
    try:
        issued = session_service.login(db, data.email, data.password, client_ip(request))
    except LoginThrottled as error:
        raise _too_many(TOO_MANY_LOGINS, error.retry_after_seconds) from None
    except LoginFailed:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=WRONG_CREDENTIALS,
        ) from None

    return _start(response, issued)


@router.post("/refresh", response_model=TokenResponse)
def refresh(
    response: Response,
    refresh_token: str | None = Cookie(default=None, alias=REFRESH_COOKIE),
    db: Session = Depends(get_db),
):
    """A new access token, from the refresh cookie. The cookie is replaced."""
    try:
        if not refresh_token:
            raise RefreshFailed()
        issued = session_service.refresh(db, refresh_token)
    except RefreshFailed:
        ended = JSONResponse(
            status_code=status.HTTP_401_UNAUTHORIZED,
            content={"detail": SESSION_ENDED},
        )
        _end(ended)
        return ended

    return _start(response, issued)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(
    refresh_token: str | None = Cookie(default=None, alias=REFRESH_COOKIE),
    db: Session = Depends(get_db),
):
    if refresh_token:
        session_service.logout(db, refresh_token)
    ended = Response(status_code=status.HTTP_204_NO_CONTENT)
    _end(ended)
    return ended


@router.post("/logout-others", response_model=TokenResponse)
def logout_others(
    response: Response,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_user),
):
    """Sign out everywhere else: every session ends, and a new one starts
    here. The other devices are out once their access token has expired."""
    user = _own_account(db, current_user)
    issued = session_service.restart(db, user)
    db.commit()
    return _start(response, issued)


@router.post("/password", response_model=TokenResponse)
def change_password(
    data: PasswordChangeRequest,
    response: Response,
    background: BackgroundTasks,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_user),
):
    """Change your own password. Every other session is signed out."""
    user = _own_account(db, current_user)

    problem = password_problem(data.new_password, user.email)
    if problem:
        raise HTTPException(status_code=422, detail=problem)

    try:
        issued = session_service.change_password(
            db, user, data.current_password, data.new_password,
        )
    except LoginFailed:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=WRONG_PASSWORD,
        ) from None

    background.add_task(
        verification_service.deliver, verification_service.password_changed_notice(issued.user.email),
    )
    return _start(response, issued)


@router.post("/password-reset", response_model=CodeSentResponse, status_code=status.HTTP_202_ACCEPTED)
def request_password_reset(
    data: PasswordRecoveryRequest,
    request: Request,
    background: BackgroundTasks,
    db: Session = Depends(get_db),
):
    """Send a code to the address, if it has an account. The answer is the
    same either way."""
    mode = _require_mail()
    try:
        message = verification_service.request_password_reset(db, data.email, client_ip(request))
    except CodeThrottled as error:
        raise _too_many_codes(error) from None
    if message is not None:
        background.add_task(verification_service.deliver, message)
    return CodeSentResponse(expires_in_minutes=verification_service.CODE_MINUTES, mode=mode)


@router.post("/password-reset/confirm", response_model=TokenResponse)
def confirm_password_reset(
    data: PasswordRecoveryConfirmRequest,
    response: Response,
    background: BackgroundTasks,
    db: Session = Depends(get_db),
):
    """Choose a new password with the code. Every session ends, and a new
    one starts here."""
    # Before the code is used up: a refused password can be corrected.
    problem = password_problem(data.new_password, data.email)
    if problem:
        raise HTTPException(status_code=422, detail=problem)
    try:
        issued = verification_service.reset_password(db, data.email, data.code, data.new_password)
    except CodeInvalid:
        raise HTTPException(status_code=400, detail=WRONG_CODE) from None

    background.add_task(
        verification_service.deliver, verification_service.password_changed_notice(issued.user.email),
    )
    return _start(response, issued)


@router.post("/email-change", response_model=CodeSentResponse, status_code=status.HTTP_202_ACCEPTED)
def request_email_change(
    data: EmailChangeRequest,
    request: Request,
    background: BackgroundTasks,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_user),
):
    """Send a code to the new address. Nothing changes until it is entered."""
    mode = _require_mail()
    user = _own_account(db, current_user)
    ip_address = client_ip(request)
    if normalize_email(data.new_email) == user.email:
        raise HTTPException(status_code=422, detail="Du loggar redan in med den adressen.")
    try:
        session_service.confirm_password(db, user, data.current_password, ip_address)
        message = verification_service.request_email_change(db, user, data.new_email, ip_address)
    except LoginThrottled as error:
        raise _too_many(TOO_MANY_LOGINS, error.retry_after_seconds) from None
    except LoginFailed:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=WRONG_PASSWORD) from None
    except CodeThrottled as error:
        raise _too_many_codes(error) from None
    except EmailTaken:
        raise HTTPException(status_code=409, detail=EMAIL_TAKEN) from None
    background.add_task(verification_service.deliver, message)
    return CodeSentResponse(expires_in_minutes=verification_service.CODE_MINUTES, mode=mode)


@router.post("/email-change/confirm", response_model=TokenResponse)
def confirm_email_change(
    data: EmailChangeConfirmRequest,
    response: Response,
    background: BackgroundTasks,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_user),
):
    """Sign in with the new address from now on. Every other session ends,
    and the old address is told."""
    user = _own_account(db, current_user)
    try:
        changed = verification_service.change_email(db, user, data.code)
    except CodeInvalid:
        raise HTTPException(status_code=400, detail=WRONG_CODE) from None
    except EmailTaken:
        raise HTTPException(status_code=409, detail=EMAIL_TAKEN) from None
    background.add_task(
        verification_service.deliver,
        verification_service.email_changed_notice(changed.old_email, changed.issued.user.email),
    )
    return _start(response, changed.issued)


@router.get("/me", response_model=OwnAccountResponse)
def get_current_user_profile(
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_user),
):
    return _own_account(db, current_user)


@router.post("/introduced", response_model=OwnAccountResponse)
def mark_introduced(
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_user),
):
    """The user has been shown around the app, or skipped it: not new any
    more, on any device. The first time counts."""
    user = _own_account(db, current_user)
    if user.introduced_at is None:
        user.introduced_at = datetime.now(timezone.utc)
        db.commit()
    return user
