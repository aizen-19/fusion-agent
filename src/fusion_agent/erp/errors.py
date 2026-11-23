"""What can go wrong talking to the ERP, as types the agent can act on.

None of these ever carry the caller's token.
"""
from __future__ import annotations


class ErpError(Exception):
    """Base class. `status` is the HTTP status when there was one."""

    def __init__(self, message: str = "", status: int | None = None):
        super().__init__(message)
        self.message = message
        self.status = status


class ErpAuthError(ErpError):
    """401: the session token is missing, invalid or expired."""


class ErpForbidden(ErpError):
    """403: signed in, but this role may not do that. A normal answer, not a fault."""


class ErpNotFound(ErpError):
    """404: no such record for this user."""


class ErpUnavailable(ErpError):
    """Timeout, connection failure or 5xx after retries."""


class ErpBadResponse(ErpError):
    """The ERP answered, but not with something we can safely use."""


class ErpRejected(ErpError):
    """400/409/422: the ERP understood the request and refused it, with a reason.

    A definite "no" (for example a closed drop window or a duplicate request), unlike a
    timeout, where nobody knows whether a write happened.
    """
