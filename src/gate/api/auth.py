"""Authentication API endpoints (`/api/v1/auth/*`)."""
from __future__ import annotations

from flask import Blueprint, jsonify
from flask.typing import ResponseReturnValue

from gate.auth.decorators import current_actor_user, login_required

auth_api_bp = Blueprint("auth_api", __name__, url_prefix="/auth")


@auth_api_bp.get("/me")
@login_required
def me() -> ResponseReturnValue:
    """Return the authenticated user's identity and role permissions."""
    user = current_actor_user()
    return (
        jsonify(
            {
                "id": str(user.id),
                "email": user.email,
                "full_name": user.full_name,
                "role": user.role,
                "can_approve_rules": user.can_approve_rules,
            }
        ),
        200,
    )
