from typing import Literal

from pydantic import BaseModel, Field, create_model
from typing_extensions import TypeForm

from repalis.config import settings
from repalis.exceptions import RepalisError


class RepalisAuthError(RepalisError):
    """
    Base exception class for authentication errors.
    """


class UnavailableFactorError(RepalisAuthError):
    """
    Exception raised when a requested authentication factor is unavailable for the
    given authentication session.
    """

    def __init__(self, factor: str) -> None:
        self.factor = factor
        message = "The requested authentication factor is not available for this authentication session"
        super().__init__(message, 403)


class SessionNotFreshError(RepalisAuthError):
    """
    Exception raised when an operation requires a recently authenticated session.
    """

    def __init__(self) -> None:
        message = (
            "This action requires a recently authenticated session. "
            "Please sign in again."
        )
        super().__init__(message, 403)


class InvalidRequestedOrganization(RepalisAuthError):
    """
    Exception raised when the ``Repalis-Organization`` header is malformed.
    """

    def __init__(self, message: str) -> None:
        super().__init__(message, 400)


class RequestedOrganizationNotAccessible(RepalisAuthError):
    """
    Exception raised when the ``Repalis-Organization`` header names an organization
    the credential can't access.
    """

    def __init__(self) -> None:
        message = (
            "The organization in the Repalis-Organization header "
            "is not accessible with this credential."
        )
        super().__init__(message, 403)


class SSORequired(RepalisAuthError):
    """
    Exception raised when the email belongs to a domain whose organization
    enforces SSO.
    """

    def __init__(self, redirect_url: str) -> None:
        self.redirect_url = redirect_url
        message = "This email domain signs in through single sign-on."
        super().__init__(message, 409)

    @classmethod
    def schema(cls) -> type[BaseModel]:
        existing: type[BaseModel] | None = cls.__dict__.get("_schema")
        if existing is not None:
            return existing
        model = create_model(
            cls.__name__,
            error=(
                TypeForm(Literal["SSORequired"]),
                Field(examples=[cls.__name__]),
            ),
            detail=(str, ...),
            redirect_url=(str, ...),
        )
        cls._schema = model
        return model


class GetEmailError(RepalisAuthError):
    """
    Exception raised when there's an error getting the email from an OAuth2 provider.
    """

    def __init__(
        self,
        message: str = "An error occurred while retrieving your email from the authentication provider. Please try again.",
    ) -> None:
        super().__init__(message, 400)


class UnverifiedEmailError(GetEmailError):
    """
    Exception raised when the email from an OAuth2 provider is unverified.
    """

    def __init__(self) -> None:
        message = "The email associated with this account is unverified. Please verify your email with the authentication provider and try again."
        super().__init__(message)


class RepalisAuthRedirectionError(RepalisError):
    """
    Exception class for authentication errors
    that should be displayed nicely to the user through our UI.

    Args:
        message (str): The error message to display to the user.
        url (str, optional): The path to redirect to in the client app. Defaults to "/auth".
        **extra: Additional keyword arguments that'll be added as query parameters to the redirection URL.

    A specific exception handler will redirect to the specified path in the client app
    with the provided error message.
    """

    def __init__(
        self,
        message: str,
        url: str = settings.generate_frontend_url("/auth"),
        **extra: str,
    ) -> None:
        super().__init__(message, status_code=303)
        self.url = url
        self.extra = extra
