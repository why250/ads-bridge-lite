"""Public package interface for ads-bridge-lite."""

from ads_bridge._version import __version__
from ads_bridge.addon import addon_status, probe_qt_capability, start_addon, stop_addon
from ads_bridge.client import AdsClient, EndpointUnavailableError, ResponseProtocolError
from ads_bridge.dispatcher import MainThreadDispatcher, OperationHandler
from ads_bridge.errors import BridgeError, ErrorCategory, ErrorLayer, classify_error
from ads_bridge.operations import DEFAULT_OPERATION_REGISTRY, OperationRegistry, OperationSpec, RiskLevel
from ads_bridge.protocol import PROTOCOL, ProtocolError, RequestEnvelope, decode_request, encode_request, new_request_id
from ads_bridge.reports import CapabilityReport, DispatcherCapability, HealthReport, HealthState
from ads_bridge.results import ExecutionResult, ExecutionState, ExecutionStatus, encode_result
from ads_bridge.status import LocalStatusReport, LocalStatusState, probe_local_status

__all__ = [
    "AdsClient",
    "BridgeError",
    "CapabilityReport",
    "DEFAULT_OPERATION_REGISTRY",
    "DispatcherCapability",
    "ErrorCategory",
    "ErrorLayer",
    "EndpointUnavailableError",
    "ExecutionResult",
    "ExecutionState",
    "ExecutionStatus",
    "HealthReport",
    "HealthState",
    "LocalStatusReport",
    "LocalStatusState",
    "MainThreadDispatcher",
    "OperationHandler",
    "PROTOCOL",
    "OperationRegistry",
    "OperationSpec",
    "ProtocolError",
    "RequestEnvelope",
    "RiskLevel",
    "ResponseProtocolError",
    "__version__",
    "addon_status",
    "classify_error",
    "decode_request",
    "encode_request",
    "encode_result",
    "new_request_id",
    "probe_qt_capability",
    "probe_local_status",
    "start_addon",
    "stop_addon",
]
