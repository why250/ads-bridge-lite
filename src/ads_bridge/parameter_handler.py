"""Fixed protocol handlers for one server-owned typed parameter service."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from types import MappingProxyType
from typing import Final, cast

from ads_bridge._json import JSONValue
from ads_bridge.dispatcher import OperationHandler
from ads_bridge.errors import BridgeError, ErrorLayer
from ads_bridge.operations import DEFAULT_OPERATION_REGISTRY, OperationRegistry, OperationSpec, RiskLevel
from ads_bridge.parameter_service import ParameterService, ParameterServiceError
from ads_bridge.parameter_write import (
    PARAMETER_WRITE_OPERATION,
    ParameterWriteErrorCode,
    ParameterWriteExecutor,
    ParameterWriteRequest,
    ParameterWriteResult,
)
from ads_bridge.protocol import RequestEnvelope
from ads_bridge.schema import ObjectSchema, SchemaValidationError, StringFormat, StringSchema

PARAMETER_INSPECT_OPERATION: Final = "schematic.parameter.inspect"
PARAMETER_PREVIEW_OPERATION: Final = "schematic.parameter.preview"

_INSPECT_PAYLOAD_FIELDS: Final = frozenset({"constraint_name"})
_PREVIEW_PAYLOAD_FIELDS: Final = frozenset({"constraint_name", "proposed", "expected_current_fingerprint"})
_WRITE_PAYLOAD_FIELDS: Final = frozenset(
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

PARAMETER_INSPECT_OPERATION_SPEC: Final = OperationSpec(
    PARAMETER_INSPECT_OPERATION,
    RiskLevel.READ,
    15_000,
    True,
    ObjectSchema(properties={"constraint_name": StringSchema(128)}),
)

PARAMETER_PREVIEW_OPERATION_SPEC: Final = OperationSpec(
    PARAMETER_PREVIEW_OPERATION,
    RiskLevel.READ,
    15_000,
    True,
    ObjectSchema(
        properties={
            "constraint_name": StringSchema(128),
            "proposed": _ParameterScalarSchema(),
            "expected_current_fingerprint": StringSchema(64, StringFormat.SHA256),
        }
    ),
)

TYPED_PARAMETER_OPERATION_REGISTRY: Final = OperationRegistry(
    (
        *DEFAULT_OPERATION_REGISTRY.values(),
        PARAMETER_INSPECT_OPERATION_SPEC,
        PARAMETER_PREVIEW_OPERATION_SPEC,
        PARAMETER_WRITE_OPERATION_SPEC,
    )
)


def create_parameter_handlers(service: ParameterService) -> Mapping[str, OperationHandler]:
    """Create the exact inspect, preview, and apply handlers for one service."""

    if not isinstance(service, ParameterService):
        raise TypeError("parameter handlers require a ParameterService")
    return MappingProxyType(
        {
            PARAMETER_INSPECT_OPERATION: _create_parameter_inspect_handler(service),
            PARAMETER_PREVIEW_OPERATION: _create_parameter_preview_handler(service),
            PARAMETER_WRITE_OPERATION: _create_parameter_apply_handler(service.apply),
        }
    )


def _create_parameter_inspect_handler(service: ParameterService) -> OperationHandler:
    def handle(request: RequestEnvelope) -> Mapping[str, JSONValue] | BridgeError:
        if request.operation != PARAMETER_INSPECT_OPERATION:
            return _invalid_request("The fixed parameter-inspect handler received the wrong operation identity.")
        try:
            constraint_name = _constraint_name(request.payload, _INSPECT_PAYLOAD_FIELDS)
            return service.inspect(constraint_name).to_dict()
        except (TypeError, ValueError):
            return _invalid_request("The parameter-inspect payload does not match the fixed schema.")
        except ParameterServiceError as exc:
            return _service_failure(exc)

    return handle


def _create_parameter_preview_handler(service: ParameterService) -> OperationHandler:
    def handle(request: RequestEnvelope) -> Mapping[str, JSONValue] | BridgeError:
        if request.operation != PARAMETER_PREVIEW_OPERATION:
            return _invalid_request("The fixed parameter-preview handler received the wrong operation identity.")
        try:
            constraint_name = _constraint_name(request.payload, _PREVIEW_PAYLOAD_FIELDS)
            proposed = request.payload["proposed"]
            fingerprint = request.payload["expected_current_fingerprint"]
            if type(proposed) not in {bool, int, str} or not isinstance(fingerprint, str):
                raise TypeError("parameter preview payload scalar or fingerprint is invalid")
            return service.preview(
                constraint_name,
                cast(bool | int | str, proposed),
                expected_current_fingerprint=fingerprint,
            ).to_dict()
        except (TypeError, ValueError):
            return _invalid_request("The parameter-preview payload does not match the fixed schema.")
        except ParameterServiceError as exc:
            return _service_failure(exc)

    return handle


def create_parameter_write_handler(executor: ParameterWriteExecutor) -> OperationHandler:
    """Create, but do not register, one strict parameter-write handler."""

    if not isinstance(executor, ParameterWriteExecutor):
        raise TypeError("parameter write handler requires a ParameterWriteExecutor")

    return _create_parameter_apply_handler(executor.execute)


def _create_parameter_apply_handler(
    execute: Callable[[ParameterWriteRequest], ParameterWriteResult],
) -> OperationHandler:
    def handle(request: RequestEnvelope) -> Mapping[str, JSONValue] | BridgeError:
        if not isinstance(request, RequestEnvelope) or request.operation != PARAMETER_WRITE_OPERATION:
            return _invalid_request("The fixed parameter-write handler received the wrong operation identity.")
        try:
            command = _parse_request(request)
        except (TypeError, ValueError):
            return _invalid_request("The parameter-write payload does not match the fixed four-field schema.")

        result = execute(command)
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
    if set(payload) != _WRITE_PAYLOAD_FIELDS:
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


def _constraint_name(payload: Mapping[str, JSONValue], expected_fields: frozenset[str]) -> str:
    if set(payload) != expected_fields:
        raise ValueError("parameter payload fields do not match")
    constraint_name = payload["constraint_name"]
    if not isinstance(constraint_name, str):
        raise TypeError("parameter constraint_name must be a string")
    return constraint_name


def _invalid_request(message: str) -> BridgeError:
    return BridgeError.from_code("INVALID_REQUEST", message)


def _service_failure(error: ParameterServiceError) -> BridgeError:
    return BridgeError.from_code(
        error.code.value,
        "The typed parameter operation was rejected before mutation.",
        layer=_error_layer(error.code),
        retryable=False,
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


__all__ = [
    "PARAMETER_INSPECT_OPERATION",
    "PARAMETER_INSPECT_OPERATION_SPEC",
    "PARAMETER_PREVIEW_OPERATION",
    "PARAMETER_PREVIEW_OPERATION_SPEC",
    "PARAMETER_WRITE_OPERATION_SPEC",
    "TYPED_PARAMETER_OPERATION_REGISTRY",
    "create_parameter_handlers",
    "create_parameter_write_handler",
]
