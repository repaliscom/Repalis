from fastapi import Depends, Request
from pydantic import UUID4
from reauth.authentication_session import AuthenticationSession

from repalis.auth.authentication_session import (
    AuthenticationSessionService,
    get_authentication_session,
    get_authentication_session_service,
)
from repalis.auth.exceptions import (
    RepalisAuthError,
    SessionNotFreshError,
    SSORequired,
    UnavailableFactorError,
)
from repalis.auth.factors import PasskeyFactor, get_passkey_factor
from repalis.auth.helpers import get_sso_redirect_url
from repalis.auth.schemas import AuthenticationSession as AuthenticationSessionSchema
from repalis.authz.dependencies import AuthorizeWebUserRead, AuthorizeWebUserWriteFresh
from repalis.exceptions import ResourceNotFound
from repalis.openapi import APITag
from repalis.postgres import (
    AsyncReadSession,
    AsyncSession,
    get_db_read_session,
    get_db_session,
)
from repalis.redis import Redis, get_redis
from repalis.routing import APIRouter

from .schemas import (
    PasskeyList,
    PasskeyLoginOptionsRequest,
    PasskeyLoginVerify,
    PasskeyOptionsResponse,
    PasskeyRead,
    PasskeyRegisterVerify,
    PasskeyRename,
)
from .service import passkey as passkey_service

router = APIRouter(prefix="/passkey", tags=["auth", APITag.private])


@router.get("", response_model=PasskeyList)
async def list_passkeys(
    auth_subject: AuthorizeWebUserRead,
    session: AsyncReadSession = Depends(get_db_read_session),
) -> PasskeyList:
    """List registered passkeys for the signed-in user."""
    items = await passkey_service.list_for_user(session, auth_subject.subject.id)
    return PasskeyList(items=[PasskeyRead.model_validate(item) for item in items])


@router.post(
    "/register/options",
    response_model=PasskeyOptionsResponse,
    responses={
        403: {"model": SessionNotFreshError.schema() | RepalisAuthError.schema()}
    },
)
async def register_options(
    request: Request,
    auth_subject: AuthorizeWebUserWriteFresh,
    session: AsyncReadSession = Depends(get_db_read_session),
    redis: Redis = Depends(get_redis),
) -> PasskeyOptionsResponse:
    """Start passkey enrollment for the signed-in user."""
    challenge_token, options = await passkey_service.create_registration_options(
        session,
        redis,
        auth_subject.subject,
        origin_header=request.headers.get("origin"),
    )
    return PasskeyOptionsResponse(challenge_token=challenge_token, options=options)


@router.post(
    "/register/verify",
    status_code=201,
    response_model=PasskeyRead,
    responses={
        403: {"model": SessionNotFreshError.schema() | RepalisAuthError.schema()},
        409: {"model": RepalisAuthError.schema()},
    },
)
async def register_verify(
    body: PasskeyRegisterVerify,
    request: Request,
    auth_subject: AuthorizeWebUserWriteFresh,
    session: AsyncSession = Depends(get_db_session),
    redis: Redis = Depends(get_redis),
) -> PasskeyRead:
    """Verify and store a new passkey credential."""
    created = await passkey_service.verify_registration(
        session,
        redis,
        auth_subject.subject,
        challenge_token=body.challenge_token,
        credential=body.credential,
        device_name=body.device_name,
        user_agent=request.headers.get("user-agent"),
    )
    return PasskeyRead.model_validate(created)


@router.patch(
    "/{passkey_id}",
    response_model=PasskeyRead,
    responses={
        403: {"model": SessionNotFreshError.schema()},
        404: {"model": ResourceNotFound.schema()},
    },
)
async def rename_passkey(
    passkey_id: UUID4,
    body: PasskeyRename,
    auth_subject: AuthorizeWebUserWriteFresh,
    session: AsyncSession = Depends(get_db_session),
) -> PasskeyRead:
    """Rename a registered passkey."""
    updated = await passkey_service.rename_for_user(
        session,
        auth_subject.subject.id,
        passkey_id,
        device_name=body.device_name,
    )
    return PasskeyRead.model_validate(updated)


@router.delete(
    "/{passkey_id}",
    status_code=204,
    responses={
        403: {"model": SessionNotFreshError.schema()},
        404: {"model": ResourceNotFound.schema()},
    },
)
async def delete_passkey(
    passkey_id: UUID4,
    auth_subject: AuthorizeWebUserWriteFresh,
    session: AsyncSession = Depends(get_db_session),
) -> None:
    """Remove a registered passkey."""
    await passkey_service.delete_for_user(
        session,
        auth_subject.subject.id,
        passkey_id,
    )


@router.post(
    "/login/options",
    response_model=PasskeyOptionsResponse,
    responses={
        409: {
            "description": "The email domain signs in through single sign-on",
            "model": SSORequired.schema(),
        },
    },
)
async def login_options(
    body: PasskeyLoginOptionsRequest,
    request: Request,
    authentication_session: AuthenticationSession = Depends(get_authentication_session),
    authentication_session_service: AuthenticationSessionService = Depends(
        get_authentication_session_service
    ),
    passkey_factor: PasskeyFactor = Depends(get_passkey_factor),
    redis: Redis = Depends(get_redis),
) -> PasskeyOptionsResponse:
    """Generate a WebAuthn assertion challenge for passkey login."""
    factors = await authentication_session_service.get_available_factors(
        authentication_session
    )
    if passkey_factor not in factors:
        raise UnavailableFactorError(passkey_factor.identifier)

    if body.email is not None:
        sso_redirect_url = await get_sso_redirect_url(
            authentication_session_service.session,
            body.email,
            authentication_session.context,
        )
        if sso_redirect_url is not None:
            raise SSORequired(sso_redirect_url)

    assert authentication_session.id is not None
    challenge_token, options = await passkey_service.create_login_options(
        authentication_session_service.session,
        redis,
        authentication_session_id=authentication_session.id,
        email=body.email,
        origin_header=request.headers.get("origin"),
    )
    return PasskeyOptionsResponse(challenge_token=challenge_token, options=options)


@router.post(
    "/login/verify",
    response_model=AuthenticationSessionSchema,
    responses={
        403: {"model": RepalisAuthError.schema()},
    },
)
async def login_verify(
    body: PasskeyLoginVerify,
    authentication_session: AuthenticationSession = Depends(get_authentication_session),
    authentication_session_service: AuthenticationSessionService = Depends(
        get_authentication_session_service
    ),
    passkey_factor: PasskeyFactor = Depends(get_passkey_factor),
    redis: Redis = Depends(get_redis),
) -> AuthenticationSessionSchema:
    """Verify a passkey assertion and advance the authentication session."""
    factors = await authentication_session_service.get_available_factors(
        authentication_session
    )
    if passkey_factor not in factors:
        raise UnavailableFactorError(passkey_factor.identifier)

    assert authentication_session.id is not None
    user = await passkey_service.verify_login(
        authentication_session_service.session,
        redis,
        authentication_session_id=authentication_session.id,
        challenge_token=body.challenge_token,
        credential=body.credential,
    )
    authentication_session = await authentication_session_service.advance(
        authentication_session, user.id, passkey_factor
    )
    return await authentication_session_service.to_schema(authentication_session)
