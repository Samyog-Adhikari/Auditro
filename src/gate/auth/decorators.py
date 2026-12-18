"""Authentication and role-based authorization decorators."""
from __future__ import annotations

from collections.abc import Callable
from functools import wraps
from typing import Any, cast

from flask import current_app
from flask.typing import ResponseReturnValue
from flask_login import current_user

from gate.api.errors import AccessDeniedError
from gate.auth.models import User
from gate.extensions import login_manager

ROLE_HIERARCHY: dict[str, int] = {
    "junior": 1,
    "senior": 2,
    "manager": 3,
    "partner": 4,
    "admin": 5,
}


def has_role_at_least(user_role: str, required_role: str) -> bool:
    """Return True if user_role meets or exceeds required_role in the hierarchy."""
    return ROLE_HIERARCHY.get(user_role, 0) >= ROLE_HIERARCHY.get(required_role, 999)


def login_required[**P, R](fn: Callable[P, R]) -> Callable[P, R | ResponseReturnValue]:
    """Require an authenticated active user, delegating to Flask-Login unauthorized handler."""

    @wraps(fn)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R | ResponseReturnValue:
        if not current_app.config.get("LOGIN_DISABLED") and not getattr(
            current_user, "is_authenticated", False
        ):
            return cast(ResponseReturnValue, login_manager.unauthorized())
        return fn(*args, **kwargs)

    return wrapper


def requires_role[**P, R](
    min_role: str,
    *extra_roles: str,
    exact: bool = False,
) -> Callable[[Callable[P, R]], Callable[P, R | ResponseReturnValue]]:
    """Require an authenticated active user with the given role (or higher unless exact=True)."""
    explicit = {min_role, *extra_roles}

    def decorator(fn: Callable[P, R]) -> Callable[P, R | ResponseReturnValue]:
        @login_required
        @wraps(fn)
        def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
            role = getattr(current_user, "role", "")
            is_active = bool(getattr(current_user, "is_active", False))
            if not is_active:
                raise AccessDeniedError("User account is inactive.")
            if exact or extra_roles:
                allowed = role in explicit
            else:
                allowed = has_role_at_least(role, min_role)
            if not allowed:
                raise AccessDeniedError("Insufficient role permissions for this action.")
            return fn(*args, **kwargs)

        return wrapper

    return decorator


def requires_rule_approver[**P, R](fn: Callable[P, R]) -> Callable[P, R | ResponseReturnValue]:
    """Require an authenticated senior+ user with can_approve_rules permission."""

    @login_required
    @wraps(fn)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        if not bool(getattr(current_user, "is_active", False)):
            raise AccessDeniedError("User account is inactive.")
        if not bool(getattr(current_user, "can_approve_rules", False)):
            raise AccessDeniedError("Rule Approver permission is required.")
        return fn(*args, **kwargs)

    return wrapper


def current_actor_user() -> User:
    """Return the authenticated User instance or raise AccessDeniedError."""
    user: Any = current_user
    if not getattr(user, "is_authenticated", False) or not isinstance(user, User):
        raise AccessDeniedError("Authentication required.", status_code=401)
    return user
