"""Stable error taxonomy and safe structured bridge errors."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType
from typing import Final

from ads_bridge._json import JSONModelError, JSONValue, copy_json_object

MAX_ERROR_MESSAGE_CODEPOINTS: Final = 2_048
_ERROR_CODE_PATTERN: Final = re.compile(r"^[A-Z][A-Z0-9_]{0,63}$")
_FORBIDDEN_DETAIL_KEYS: Final = frozenset({"authorization", "password", "secret", "token", "traceback"})
_SCRIPT_TRACEBACK_CODES: Final = frozenset({"SCRIPT_SYNTAX_ERROR", "SCRIPT_RUNTIME_ERROR"})


class ErrorLayer(StrEnum):
    """Layer that rejected or failed an operation."""

    TRANSPORT = "transport"
    PROTOCOL = "protocol"
    AUTH = "auth"
    POLICY = "policy"
    QUEUE = "queue"
    DISPATCHER = "dispatcher"
    ADS = "ads"
    SERVER = "server"


class ErrorCategory(StrEnum):
    """Coarse category suitable for client-side control flow."""

    INPUT = "input"
    AUTHENTICATION = "authentication"
    POLICY = "policy"
    CONFLICT = "conflict"
    TIMEOUT = "timeout"
    CAPACITY = "capacity"
    UNAVAILABLE = "unavailable"
    HOST_STATE = "host_state"
    HOST_API = "host_api"
    INTERNAL = "internal"


@dataclass(frozen=True)
class ErrorDefinition:
    """Default classification for one stable machine-readable error code."""

    layer: ErrorLayer
    category: ErrorCategory
    retryable: bool
    http_status: int


_INTERNAL_ERROR_DEFINITION = ErrorDefinition(ErrorLayer.SERVER, ErrorCategory.INTERNAL, False, 500)
ERROR_DEFINITIONS: Mapping[str, ErrorDefinition] = MappingProxyType(
    {
        "INVALID_JSON": ErrorDefinition(ErrorLayer.PROTOCOL, ErrorCategory.INPUT, False, 400),
        "INVALID_REQUEST": ErrorDefinition(ErrorLayer.PROTOCOL, ErrorCategory.INPUT, False, 400),
        "UNSUPPORTED_PROTOCOL": ErrorDefinition(ErrorLayer.PROTOCOL, ErrorCategory.INPUT, False, 400),
        "DEADLINE_OUT_OF_RANGE": ErrorDefinition(ErrorLayer.PROTOCOL, ErrorCategory.INPUT, False, 400),
        "REQUEST_TOO_LARGE": ErrorDefinition(ErrorLayer.PROTOCOL, ErrorCategory.INPUT, False, 413),
        "PAYLOAD_TOO_LARGE": ErrorDefinition(ErrorLayer.PROTOCOL, ErrorCategory.INPUT, False, 413),
        "UNSUPPORTED_MEDIA_TYPE": ErrorDefinition(ErrorLayer.PROTOCOL, ErrorCategory.INPUT, False, 415),
        "OPERATION_NOT_ALLOWED": ErrorDefinition(ErrorLayer.POLICY, ErrorCategory.POLICY, False, 400),
        "RISK_MISMATCH": ErrorDefinition(ErrorLayer.POLICY, ErrorCategory.POLICY, False, 400),
        "UNAUTHORIZED": ErrorDefinition(ErrorLayer.AUTH, ErrorCategory.AUTHENTICATION, False, 401),
        "TARGET_MISMATCH": ErrorDefinition(ErrorLayer.POLICY, ErrorCategory.CONFLICT, True, 409),
        "TARGET_AMBIGUOUS": ErrorDefinition(ErrorLayer.POLICY, ErrorCategory.CONFLICT, True, 409),
        "INVALID_CURSOR": ErrorDefinition(ErrorLayer.PROTOCOL, ErrorCategory.INPUT, False, 400),
        "CURSOR_SOURCE_CHANGED": ErrorDefinition(ErrorLayer.ADS, ErrorCategory.CONFLICT, True, 409),
        "CURSOR_QUERY_CHANGED": ErrorDefinition(ErrorLayer.PROTOCOL, ErrorCategory.CONFLICT, False, 409),
        "ITEM_LIMIT_EXCEEDED": ErrorDefinition(ErrorLayer.ADS, ErrorCategory.CAPACITY, False, 413),
        "REQUEST_IN_PROGRESS": ErrorDefinition(ErrorLayer.QUEUE, ErrorCategory.CONFLICT, True, 409),
        "REQUEST_ID_CONFLICT": ErrorDefinition(ErrorLayer.PROTOCOL, ErrorCategory.CONFLICT, False, 409),
        "ACTIVATION_CONFLICT": ErrorDefinition(ErrorLayer.POLICY, ErrorCategory.CONFLICT, True, 409),
        "ACTIVATION_BUSY": ErrorDefinition(ErrorLayer.QUEUE, ErrorCategory.CONFLICT, True, 409),
        "ROLLBACK_UNAVAILABLE": ErrorDefinition(ErrorLayer.POLICY, ErrorCategory.CONFLICT, False, 409),
        "RELEASE_INVALID": ErrorDefinition(ErrorLayer.POLICY, ErrorCategory.POLICY, False, 400),
        "RELEASE_INCOMPATIBLE": ErrorDefinition(ErrorLayer.POLICY, ErrorCategory.POLICY, False, 400),
        "ACTIVATION_FAILED": ErrorDefinition(ErrorLayer.SERVER, ErrorCategory.INTERNAL, False, 500),
        "DEADLINE_EXCEEDED": ErrorDefinition(ErrorLayer.QUEUE, ErrorCategory.TIMEOUT, False, 408),
        "QUEUE_FULL": ErrorDefinition(ErrorLayer.QUEUE, ErrorCategory.CAPACITY, True, 429),
        "DISPATCHER_UNAVAILABLE": ErrorDefinition(
            ErrorLayer.DISPATCHER,
            ErrorCategory.UNAVAILABLE,
            True,
            503,
        ),
        "GUI_CAPABILITY_UNAVAILABLE": ErrorDefinition(
            ErrorLayer.DISPATCHER,
            ErrorCategory.UNAVAILABLE,
            True,
            503,
        ),
        "ENDPOINT_UNAVAILABLE": ErrorDefinition(ErrorLayer.TRANSPORT, ErrorCategory.UNAVAILABLE, True, 503),
        "NOT_PDE_APP": ErrorDefinition(ErrorLayer.ADS, ErrorCategory.HOST_STATE, False, 503),
        "NO_ACTIVE_WORKSPACE": ErrorDefinition(ErrorLayer.ADS, ErrorCategory.HOST_STATE, True, 409),
        "NO_ACTIVE_SCHEMATIC": ErrorDefinition(ErrorLayer.ADS, ErrorCategory.HOST_STATE, True, 409),
        "ADS_API_ERROR": ErrorDefinition(ErrorLayer.ADS, ErrorCategory.HOST_API, False, 500),
        "CONSTRAINT_NOT_ALLOWED": ErrorDefinition(ErrorLayer.POLICY, ErrorCategory.POLICY, False, 400),
        "RECONCILIATION_REQUIRED": ErrorDefinition(ErrorLayer.SERVER, ErrorCategory.CONFLICT, False, 409),
        "RECONCILIATION_STATE_UNAVAILABLE": ErrorDefinition(ErrorLayer.SERVER, ErrorCategory.INTERNAL, False, 500),
        "FRESH_READ_FAILED": ErrorDefinition(ErrorLayer.ADS, ErrorCategory.HOST_API, False, 500),
        "FRESH_READ_COMPLETION_UNKNOWN": ErrorDefinition(ErrorLayer.ADS, ErrorCategory.HOST_STATE, False, 409),
        "VALIDATION_FAILED": ErrorDefinition(ErrorLayer.POLICY, ErrorCategory.POLICY, False, 400),
        "PREVIEW_REJECTED": ErrorDefinition(ErrorLayer.POLICY, ErrorCategory.CONFLICT, False, 409),
        "POLICY_DENIED": ErrorDefinition(ErrorLayer.POLICY, ErrorCategory.POLICY, False, 400),
        "TRANSACTION_OPEN_FAILED": ErrorDefinition(ErrorLayer.ADS, ErrorCategory.HOST_API, False, 500),
        "TRANSACTION_OPEN_COMPLETION_UNKNOWN": ErrorDefinition(ErrorLayer.ADS, ErrorCategory.HOST_STATE, False, 409),
        "MUTATION_FAILED": ErrorDefinition(ErrorLayer.ADS, ErrorCategory.HOST_API, False, 500),
        "MUTATION_COMPLETION_UNKNOWN": ErrorDefinition(ErrorLayer.ADS, ErrorCategory.HOST_STATE, False, 409),
        "UPDATE_FAILED": ErrorDefinition(ErrorLayer.ADS, ErrorCategory.HOST_API, False, 500),
        "UPDATE_COMPLETION_UNKNOWN": ErrorDefinition(ErrorLayer.ADS, ErrorCategory.HOST_STATE, False, 409),
        "COMMIT_FAILED": ErrorDefinition(ErrorLayer.ADS, ErrorCategory.HOST_API, False, 500),
        "COMMIT_COMPLETION_UNKNOWN": ErrorDefinition(ErrorLayer.ADS, ErrorCategory.HOST_STATE, False, 409),
        "SAVE_FAILED": ErrorDefinition(ErrorLayer.ADS, ErrorCategory.HOST_API, False, 500),
        "SAVE_COMPLETION_UNKNOWN": ErrorDefinition(ErrorLayer.ADS, ErrorCategory.HOST_STATE, False, 409),
        "RE_READ_FAILED": ErrorDefinition(ErrorLayer.ADS, ErrorCategory.HOST_API, False, 500),
        "RE_READ_COMPLETION_UNKNOWN": ErrorDefinition(ErrorLayer.ADS, ErrorCategory.HOST_STATE, False, 409),
        "RE_READ_MISMATCH": ErrorDefinition(ErrorLayer.ADS, ErrorCategory.CONFLICT, False, 409),
        "SCRIPT_SYNTAX_ERROR": ErrorDefinition(ErrorLayer.PROTOCOL, ErrorCategory.INPUT, False, 400),
        "SCRIPT_RUNTIME_ERROR": ErrorDefinition(ErrorLayer.ADS, ErrorCategory.HOST_API, False, 400),
        "SCRIPT_RESULT_MISSING": ErrorDefinition(ErrorLayer.PROTOCOL, ErrorCategory.INPUT, False, 400),
        "SCRIPT_RESULT_INVALID": ErrorDefinition(ErrorLayer.PROTOCOL, ErrorCategory.INPUT, False, 400),
        "HANDLER_ERROR": ErrorDefinition(ErrorLayer.ADS, ErrorCategory.HOST_API, False, 500),
        "RESPONSE_TOO_LARGE": ErrorDefinition(ErrorLayer.SERVER, ErrorCategory.INTERNAL, False, 500),
        "SERVER_SHUTTING_DOWN": ErrorDefinition(ErrorLayer.SERVER, ErrorCategory.UNAVAILABLE, True, 503),
        "INTERNAL_ERROR": _INTERNAL_ERROR_DEFINITION,
    }
)


def classify_error(code: str) -> ErrorDefinition:
    """Return the stable classification or fail closed as an internal error."""

    return ERROR_DEFINITIONS.get(code, _INTERNAL_ERROR_DEFINITION)


def _contains_forbidden_detail_key(
    value: JSONValue,
    *,
    allow_root_traceback: bool = False,
    depth: int = 0,
) -> bool:
    if isinstance(value, dict):
        return any(
            (
                key.casefold() in _FORBIDDEN_DETAIL_KEYS
                and not (allow_root_traceback and depth == 0 and key.casefold() == "traceback")
            )
            or _contains_forbidden_detail_key(child, allow_root_traceback=allow_root_traceback, depth=depth + 1)
            for key, child in value.items()
        )
    if isinstance(value, list):
        return any(
            _contains_forbidden_detail_key(child, allow_root_traceback=allow_root_traceback, depth=depth + 1)
            for child in value
        )
    return False


@dataclass(frozen=True)
class BridgeError:
    """Safe error payload returned across process and transport boundaries."""

    layer: ErrorLayer
    code: str
    message: str
    retryable: bool
    details: Mapping[str, JSONValue]

    def __post_init__(self) -> None:
        """Validate bounds and make a defensive copy of safe JSON details."""

        if not isinstance(self.layer, ErrorLayer):
            raise TypeError("error layer must be an ErrorLayer")
        if not isinstance(self.code, str) or _ERROR_CODE_PATTERN.fullmatch(self.code) is None:
            raise ValueError("error code must be a bounded uppercase identifier")
        if not isinstance(self.message, str) or not 1 <= len(self.message) <= MAX_ERROR_MESSAGE_CODEPOINTS:
            raise ValueError("error message must be a non-empty bounded string")
        if type(self.retryable) is not bool:
            raise TypeError("error retryable flag must be a boolean")
        try:
            details = copy_json_object(self.details, path="error.details")
        except JSONModelError as exc:
            raise ValueError(str(exc)) from exc
        if _contains_forbidden_detail_key(details, allow_root_traceback=self.code in _SCRIPT_TRACEBACK_CODES):
            raise ValueError("error details contain a forbidden sensitive field")
        object.__setattr__(self, "details", details)

    @property
    def category(self) -> ErrorCategory:
        """Return the stable coarse category for client control flow."""

        return classify_error(self.code).category

    @property
    def http_status(self) -> int:
        """Return the default HTTP mapping without coupling the model to HTTP."""

        return classify_error(self.code).http_status

    @classmethod
    def from_code(
        cls,
        code: str,
        message: str,
        *,
        details: Mapping[str, JSONValue] | None = None,
        layer: ErrorLayer | None = None,
        retryable: bool | None = None,
    ) -> BridgeError:
        """Build a bounded error using classification defaults with explicit overrides."""

        definition = classify_error(code)
        safe_message = message[:MAX_ERROR_MESSAGE_CODEPOINTS] or "Unspecified bridge error."
        return cls(
            layer=definition.layer if layer is None else layer,
            code=code,
            message=safe_message,
            retryable=definition.retryable if retryable is None else retryable,
            details={} if details is None else details,
        )

    @classmethod
    def from_dict(cls, value: Mapping[str, object]) -> BridgeError:
        """Parse an exact error object received from a trusted framing layer."""

        expected = {"layer", "code", "message", "retryable", "details"}
        if set(value) != expected:
            raise ValueError("error fields do not match the result schema")
        layer_value = value["layer"]
        if not isinstance(layer_value, str):
            raise ValueError("error layer is invalid")
        try:
            layer = ErrorLayer(layer_value)
        except (TypeError, ValueError) as exc:
            raise ValueError("error layer is invalid") from exc
        code = value["code"]
        message = value["message"]
        retryable = value["retryable"]
        details = value["details"]
        if not isinstance(code, str) or not isinstance(message, str):
            raise ValueError("error code and message must be strings")
        if type(retryable) is not bool or not isinstance(details, Mapping):
            raise ValueError("error retryable or details field has an invalid type")
        return cls(layer=layer, code=code, message=message, retryable=retryable, details=details)

    def to_dict(self) -> dict[str, JSONValue]:
        """Return a fresh JSON object using the stable public error schema."""

        return {
            "layer": self.layer.value,
            "code": self.code,
            "message": self.message,
            "retryable": self.retryable,
            "details": copy_json_object(self.details, path="error.details"),
        }


__all__ = [
    "ERROR_DEFINITIONS",
    "MAX_ERROR_MESSAGE_CODEPOINTS",
    "BridgeError",
    "ErrorCategory",
    "ErrorDefinition",
    "ErrorLayer",
    "classify_error",
]
