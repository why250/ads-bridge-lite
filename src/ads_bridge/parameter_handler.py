"""Unregistered strict handler for one server-owned parameter-write executor."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Final, cast

from ads_bridge._json import JSONValue
from ads_bridge.dispatcher import OperationHandler
from ads_bridge.errors import BridgeError, ErrorLayer
from ads_bridge.operations import OperationSpec, RiskLevel
from ads_bridge.parameter_write import (
    PARAMETER_WRITE_OPERATION,
    ParameterWriteErrorCode,
    ParameterWriteExecutor,
    ParameterWriteRequest,
)
from ads_bridge.protocol import RequestEnvelope
from ads_bridge.schema import ObjectSchema, SchemaValidationError, StringFormat, StringSchema

_PAYLOAD_FIELDS: Final = frozenset(
    {
        "constraint_name",
        "proposed",
        "expected_current_fingerprint",
        "expected_preview_fingerprint",
    }
)

_POLICY_FAILURES: Final = frozenset(
    {
        ParameterWriteErrorCode.CONSTRAINT_NOT_ALLOWED,
        ParameterWriteErrorCode.VALIDATION_FAILED,
        ParameterWriteErrorCode.PREVIEW_REJECTED,
        ParameterWriteErrorCode.POLICY_DENIED,
    }
)


class _ParameterScalarSchema:
    def validate(self, value: object, *, path: str) -> None:
        if type(value) not in {bool, int, str}:
            raise SchemaValidationError(path, "must be a boolean, integer, or string scalar.")
        if isinstance(value, str) and len(value) > 4_096:
            raise SchemaValidationError(path, "must contain at most 4096 code points.")


PARAMETER_WRITE_OPERATION_SPEC: Final = OperationSpec(
    PARAMETER_WRITE_OPERATION,
    RiskLevel.WRITE,
    30_000,
    True,
    ObjectSchema(
        properties={
            "constraint_name": StringSchema(128),
            "proposed": _ParameterScalarSchema(),
            "expected_current_fingerprint": StringSchema(64, StringFormat.SHA256),
            "expected_preview_fingerprint": StringSchema(64, StringFormat.SHA256),
        }
    ),
)


def create_parameter_write_handler(executor: ParameterWriteExecutor) -> OperationHandler:
    """Create, but do not register, one strict parameter-write handler."""

    if not isinstance(executor, ParameterWriteExecutor):
        raise TypeError("parameter write handler requires a ParameterWriteExecutor")

    def handle(request: RequestEnvelope) -> Mapping[str, JSONValue] | BridgeError:
        if not isinstance(request, RequestEnvelope) or request.operation != PARAMETER_WRITE_OPERATION:
            return BridgeError.from_code(
                "INVALID_REQUEST",
                "The fixed parameter-write handler received the wrong operation identity.",
            )
        try:
            command = _parse_request(request)
        except (TypeError, ValueError):
            return BridgeError.from_code(
                "INVALID_REQUEST",
                "The parameter-write payload does not match the fixed four-field schema.",
            )

        result = executor.execute(command)
        encoded = result.to_dict()
        if result.boundary.succeeded:
            return encoded
        error_code = result.error_code
        if error_code is None:  # pragma: no cover - enforced by ParameterWriteResult
            raise RuntimeError("a failed parameter write did not provide an error code")
        return BridgeError.from_code(
            error_code.value,
            "The parameter write did not complete successfully.",
            details={"parameter_write_result": encoded},
            layer=_error_layer(error_code),
            retryable=False,
        )

    return handle


def _parse_request(request: RequestEnvelope) -> ParameterWriteRequest:
    payload = request.payload
    if set(payload) != _PAYLOAD_FIELDS:
        raise ValueError("parameter write payload fields do not match")
    proposed = payload["proposed"]
    if type(proposed) not in {bool, int, str}:
        raise TypeError("parameter write proposed value is not a scalar")
    return ParameterWriteRequest(
        request_id=request.request_id,
        constraint_name=cast(str, payload["constraint_name"]),
        proposed=cast(bool | int | str, proposed),
        expected_current_fingerprint=cast(str, payload["expected_current_fingerprint"]),
        expected_preview_fingerprint=cast(str, payload["expected_preview_fingerprint"]),
    )


def _error_layer(code: ParameterWriteErrorCode) -> ErrorLayer:
    if code in _POLICY_FAILURES:
        return ErrorLayer.POLICY
    if code in {
        ParameterWriteErrorCode.RECONCILIATION_REQUIRED,
        ParameterWriteErrorCode.RECONCILIATION_STATE_UNAVAILABLE,
    }:
        return ErrorLayer.SERVER
    return ErrorLayer.ADS


__all__ = ["PARAMETER_WRITE_OPERATION_SPEC", "create_parameter_write_handler"]
