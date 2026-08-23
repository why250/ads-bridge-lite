"""Unit tests for the strict ADS-local Unix-socket client."""

from __future__ import annotations

import json
import stat
import sys
import unittest
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

SOURCE_ROOT = Path(__file__).resolve().parents[2] / "src"
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

import ads_bridge.client as client_module  # noqa: E402
from ads_bridge._json import JSONValue  # noqa: E402
from ads_bridge.client import (  # noqa: E402
    AdsClient,
    EndpointUnavailableError,
    ForwardedAdsClient,
    ResponseProtocolError,
)
from ads_bridge.errors import BridgeError  # noqa: E402
from ads_bridge.m4_myworkspace_target import (  # noqa: E402
    M5_SIMULATION_OPERATION,
    M5_TYPED_SDK_OPERATION_REGISTRY,
)
from ads_bridge.operations import RAW_DEMO_OPERATION_REGISTRY  # noqa: E402
from ads_bridge.parameter_handler import (  # noqa: E402
    PARAMETER_INSPECT_OPERATION,
)
from ads_bridge.protocol import ProtocolError, decode_request  # noqa: E402
from ads_bridge.results import ExecutionResult, ExecutionState, encode_result  # noqa: E402


class _FakeSocket:
    def __init__(self, response_factory: object) -> None:
        self._response_factory = response_factory
        self._chunks: list[bytes] = []
        self.timeout: float | None = None
        self.connected_path: str | None = None
        self.sent_frame: bytes | None = None

    def __enter__(self) -> _FakeSocket:
        return self

    def __exit__(self, *_arguments: object) -> None:
        return None

    def settimeout(self, timeout: float) -> None:
        self.timeout = timeout

    def connect(self, socket_path: str) -> None:
        self.connected_path = socket_path

    def getsockopt(self, *_arguments: object) -> bytes:
        return b""

    def sendall(self, frame: bytes) -> None:
        self.sent_frame = frame
        if not callable(self._response_factory):
            raise TypeError("fake response factory is not callable")
        response = self._response_factory(frame)
        if not isinstance(response, bytes):
            raise TypeError("fake response factory did not return bytes")
        self._chunks = [response]

    def recv(self, _size: int) -> bytes:
        return self._chunks.pop(0) if self._chunks else b""


class AdsClientTests(unittest.TestCase):
    """Verify local construction, transport failures, framing, and identity."""

    @staticmethod
    def _success_response(frame: bytes) -> bytes:
        request = decode_request(frame[:-1])
        return encode_result(ExecutionResult.success(request, data={"operation": request.operation}))

    @staticmethod
    def _failure_response(frame: bytes) -> bytes:
        request = decode_request(frame[:-1])
        result = ExecutionResult.failure(
            request_id=request.request_id,
            operation=request.operation,
            error=BridgeError.from_code("NO_ACTIVE_WORKSPACE", "No active workspace."),
            execution_state=ExecutionState.COMPLETED,
        )
        return encode_result(result)

    def _call_with_fake(
        self,
        response_factory: object,
        operation: str = "health",
        *,
        payload: dict[str, JSONValue] | None = None,
        deadline_ms: int | None = None,
        request_id: str | None = None,
    ) -> ExecutionResult:
        fake_socket = _FakeSocket(response_factory)
        client = AdsClient.local("/runtime/endpoint.sock", timeout_seconds=7.5)
        with (
            mock.patch("ads_bridge.client._validate_local_endpoint", return_value=(1000, 1)),
            mock.patch("ads_bridge.client._validate_peer_credentials"),
            mock.patch("ads_bridge.client.socket.socket", return_value=fake_socket),
        ):
            result = client.call(
                operation,
                payload=payload,
                deadline_ms=deadline_ms,
                request_id=request_id,
            )
        self.assertEqual(fake_socket.timeout, 7.5)
        self.assertEqual(fake_socket.connected_path, "/runtime/endpoint.sock")
        self.assertIsNotNone(fake_socket.sent_frame)
        return result

    def test_local_factory_is_side_effect_free_and_validates_configuration(self) -> None:
        client = AdsClient.local("/runtime/endpoint.sock", timeout_seconds=2)
        self.assertEqual(client.socket_path, "/runtime/endpoint.sock")
        self.assertEqual(client.timeout_seconds, 2.0)

        with self.assertRaisesRegex(ValueError, "absolute Unix path"):
            AdsClient.local("relative.sock")
        for invalid_timeout in (0, -1, True, float("inf"), 301):
            with self.subTest(timeout=invalid_timeout), self.assertRaisesRegex(ValueError, "timeout_seconds"):
                AdsClient.local("/runtime/endpoint.sock", timeout_seconds=invalid_timeout)

    def test_absent_endpoint_is_classified_without_exposing_host_details(self) -> None:
        client = AdsClient.local("/definitely-absent/ads-bridge/endpoint.sock")
        cause = FileNotFoundError("host path must not cross the public boundary")
        unavailable = EndpointUnavailableError("ADS local endpoint is unavailable or stale")
        unavailable.__cause__ = cause
        with (
            mock.patch("ads_bridge.client._validate_local_endpoint", side_effect=unavailable),
            self.assertRaises(EndpointUnavailableError) as caught,
        ):
            client.call("health")

        self.assertEqual(str(caught.exception), "ADS local endpoint is unavailable or stale")
        self.assertIs(caught.exception.__cause__, cause)

    def test_endpoint_node_requires_same_owner_private_directory_and_socket(self) -> None:
        safe_parent = SimpleNamespace(st_mode=stat.S_IFDIR | 0o700, st_uid=1000)
        safe_socket = SimpleNamespace(st_mode=stat.S_IFSOCK | 0o600, st_uid=1000)
        unsafe_cases = {
            "parent_permissions": (SimpleNamespace(st_mode=stat.S_IFDIR | 0o755, st_uid=1000), safe_socket),
            "parent_owner": (SimpleNamespace(st_mode=stat.S_IFDIR | 0o700, st_uid=2000), safe_socket),
            "socket_type": (safe_parent, SimpleNamespace(st_mode=stat.S_IFREG | 0o600, st_uid=1000)),
            "socket_permissions": (safe_parent, SimpleNamespace(st_mode=stat.S_IFSOCK | 0o660, st_uid=1000)),
            "socket_owner": (safe_parent, SimpleNamespace(st_mode=stat.S_IFSOCK | 0o600, st_uid=2000)),
        }
        platform_context = (
            mock.patch("ads_bridge.client.os.getuid", return_value=1000, create=True),
            mock.patch("ads_bridge.client.socket.AF_UNIX", 1, create=True),
        )
        with (
            platform_context[0],
            platform_context[1],
            mock.patch("ads_bridge.client.os.lstat", side_effect=[safe_parent, safe_socket]),
        ):
            self.assertEqual(client_module._validate_local_endpoint("/runtime/endpoint.sock"), (1000, 1))

        for name, metadata in unsafe_cases.items():
            with (
                self.subTest(name=name),
                mock.patch("ads_bridge.client.os.getuid", return_value=1000, create=True),
                mock.patch("ads_bridge.client.socket.AF_UNIX", 1, create=True),
                mock.patch("ads_bridge.client.os.lstat", side_effect=metadata),
                self.assertRaisesRegex(EndpointUnavailableError, "unsafe"),
            ):
                client_module._validate_local_endpoint("/runtime/endpoint.sock")

    def test_success_and_typed_host_failure_return_execution_results(self) -> None:
        succeeded = self._call_with_fake(self._success_response)
        self.assertTrue(succeeded.ok)
        self.assertEqual(succeeded.data, {"operation": "health"})

        failed = self._call_with_fake(self._failure_response)
        self.assertFalse(failed.ok)
        self.assertIsNotNone(failed.error)
        assert failed.error is not None
        self.assertEqual(failed.error.code, "NO_ACTIVE_WORKSPACE")

    def test_payload_and_deadline_are_encoded_before_transport(self) -> None:
        observed: list[object] = []

        def inspect_request(frame: bytes) -> bytes:
            request = decode_request(frame[:-1])
            observed.extend((request.operation, request.payload, request.deadline_ms))
            return encode_result(ExecutionResult.success(request, data={"accepted": True}))

        result = self._call_with_fake(
            inspect_request,
            "schematic.inspect_active",
            payload={"max_items_per_section": 25, "include_parameter_values": False},
            deadline_ms=1_234,
        )

        self.assertTrue(result.ok)
        self.assertEqual(
            observed,
            [
                "schematic.inspect_active",
                {"max_items_per_section": 25, "include_parameter_values": False},
                1_234,
            ],
        )

    def test_local_script_methods_use_only_the_explicit_script_registry(self) -> None:
        observed: list[object] = []

        def script_response(frame: bytes) -> bytes:
            request = decode_request(frame[:-1], registry=RAW_DEMO_OPERATION_REGISTRY)
            observed.extend((request.operation, request.risk.value, request.payload, request.deadline_ms))
            return encode_result(
                ExecutionResult.success(
                    request,
                    data={"schema": "ads-bridge-script-execution/2", "language": "python", "result": 42},
                )
            )

        fake_socket = _FakeSocket(script_response)
        client = AdsClient.local("/runtime/endpoint.sock", timeout_seconds=7.5)
        with (
            mock.patch("ads_bridge.client._validate_local_endpoint", return_value=(1000, 1)),
            mock.patch("ads_bridge.client._validate_peer_credentials"),
            mock.patch("ads_bridge.client.socket.socket", return_value=fake_socket),
        ):
            result = client.execute_python_raw_demo("bridge_result = 6 * 7", deadline_ms=1_234)

        self.assertTrue(result.ok)
        self.assertEqual(
            observed,
            ["script.execute", "run", {"language": "python", "source": "bridge_result = 6 * 7"}, 1_234],
        )

        observed.clear()
        with (
            mock.patch("ads_bridge.client._validate_local_endpoint", return_value=(1000, 1)),
            mock.patch("ads_bridge.client._validate_peer_credentials"),
            mock.patch("ads_bridge.client.socket.socket", return_value=_FakeSocket(script_response)),
        ):
            result = client.execute_ael('strcat("r0-", "ael");')

        self.assertTrue(result.ok)
        self.assertEqual(
            observed,
            ["script.execute", "run", {"language": "ael", "source": 'strcat("r0-", "ael");'}, 10_000],
        )

    def test_typed_sdk_transport_uses_only_the_explicit_sdk_registry(self) -> None:
        observed: list[object] = []

        def sdk_response(frame: bytes) -> bytes:
            request = decode_request(frame[:-1], registry=M5_TYPED_SDK_OPERATION_REGISTRY)
            observed.extend((request.operation, request.risk.value, request.payload))
            return encode_result(ExecutionResult.success(request, data={"accepted": True}))

        fake_socket = _FakeSocket(sdk_response)
        client = AdsClient.local("/runtime/endpoint.sock")
        with (
            mock.patch("ads_bridge.client._validate_local_endpoint", return_value=(1000, 1)),
            mock.patch("ads_bridge.client._validate_peer_credentials"),
            mock.patch("ads_bridge.client.socket.socket", return_value=fake_socket),
        ):
            result = client.call_sdk_operation(
                PARAMETER_INSPECT_OPERATION,
                payload={"constraint_name": "fixture.src1.vdc"},
            )

        self.assertTrue(result.ok)
        self.assertEqual(
            observed,
            [PARAMETER_INSPECT_OPERATION, "read", {"constraint_name": "fixture.src1.vdc"}],
        )

        observed.clear()
        with (
            mock.patch("ads_bridge.client._validate_local_endpoint", return_value=(1000, 1)),
            mock.patch("ads_bridge.client._validate_peer_credentials"),
            mock.patch("ads_bridge.client.socket.socket", return_value=_FakeSocket(sdk_response)),
        ):
            simulation = client.call_sdk_operation(M5_SIMULATION_OPERATION, payload={})

        self.assertTrue(simulation.ok)
        self.assertEqual(observed, [M5_SIMULATION_OPERATION, "run", {}])
        with self.assertRaises(ProtocolError):
            client.call_sdk_operation("script.execute", payload={"language": "python", "source": "pass"})

    def test_explicit_request_id_is_preserved_for_safe_replay(self) -> None:
        request_id = "00000000-0000-0000-0000-000000000123"
        result = self._call_with_fake(self._success_response, request_id=request_id)

        self.assertTrue(result.ok)
        self.assertEqual(result.request_id, request_id)

    def test_response_identity_mismatch_is_rejected(self) -> None:
        def mismatched(frame: bytes) -> bytes:
            request = decode_request(frame[:-1])
            value = ExecutionResult.success(request, data={}).to_dict()
            value["request_id"] = "00000000-0000-0000-0000-000000000000"
            return json.dumps(value, separators=(",", ":")).encode("utf-8") + b"\n"

        with self.assertRaisesRegex(ResponseProtocolError, "identity"):
            self._call_with_fake(mismatched)

    def test_malformed_duplicate_non_finite_and_multiple_frames_are_rejected(self) -> None:
        invalid_responses = {
            "invalid_utf8": b"\xff\n",
            "duplicate_key": b'{"protocol":"ads-bridge/1","protocol":"ads-bridge/1"}\n',
            "non_finite": b'{"value":NaN}\n',
            "multiple_frames": b"{}\n{}\n",
        }
        for name, response in invalid_responses.items():
            with self.subTest(name=name), self.assertRaises(ResponseProtocolError):
                self._call_with_fake(lambda _frame, response=response: response)

    def test_operation_validation_happens_before_endpoint_access(self) -> None:
        client = AdsClient.local("/runtime/endpoint.sock")
        with (
            mock.patch("ads_bridge.client._validate_local_endpoint") as endpoint_validation,
            self.assertRaisesRegex(ProtocolError, "fixed registry"),
        ):
            client.call("raw.python")
        endpoint_validation.assert_not_called()

    def test_forwarded_client_is_loopback_only_and_uses_the_same_strict_protocol(self) -> None:
        fake_socket = _FakeSocket(self._success_response)
        client = ForwardedAdsClient(48766, timeout_seconds=4)
        with mock.patch("ads_bridge.client.socket.create_connection", return_value=fake_socket) as connect:
            result = client.call("health")

        self.assertTrue(result.ok)
        self.assertEqual(client.local_endpoint, ("127.0.0.1", 48766))
        self.assertEqual(client.timeout_seconds, 4.0)
        connect.assert_called_once_with(("127.0.0.1", 48766), timeout=4.0)
        self.assertEqual(fake_socket.timeout, 4.0)

        for local_port in (0, 65536, True):
            with self.subTest(local_port=local_port), self.assertRaises(ValueError):
                ForwardedAdsClient(local_port)

    def test_forwarded_script_methods_use_loopback_and_explicit_script_registry(self) -> None:
        def script_response(frame: bytes) -> bytes:
            request = decode_request(frame[:-1], registry=RAW_DEMO_OPERATION_REGISTRY)
            return encode_result(
                ExecutionResult.success(
                    request,
                    data={"schema": "ads-bridge-script-execution/2", "language": "python", "result": True},
                )
            )

        fake_socket = _FakeSocket(script_response)
        client = ForwardedAdsClient(48766, timeout_seconds=4)
        with mock.patch("ads_bridge.client.socket.create_connection", return_value=fake_socket) as connect:
            result = client.execute_python_raw_demo("bridge_result = True")

        self.assertTrue(result.ok)
        connect.assert_called_once_with(("127.0.0.1", 48766), timeout=4.0)

        second_socket = _FakeSocket(script_response)
        with mock.patch("ads_bridge.client.socket.create_connection", return_value=second_socket):
            ael_result = client.execute_ael('strcat("r0-", "ael");')
        self.assertTrue(ael_result.ok)

    def test_forwarded_client_redacts_loopback_connection_failure(self) -> None:
        client = ForwardedAdsClient(48766)
        with (
            mock.patch(
                "ads_bridge.client.socket.create_connection",
                side_effect=OSError("sensitive local process details"),
            ),
            self.assertRaises(EndpointUnavailableError) as caught,
        ):
            client.call("health")

        self.assertEqual(str(caught.exception), "ADS forwarded endpoint is unavailable or stale")
        self.assertNotIn("sensitive", str(caught.exception))

    def test_payload_and_deadline_validation_happen_before_endpoint_access(self) -> None:
        client = AdsClient.local("/runtime/endpoint.sock")
        invalid_calls: tuple[Callable[[], object], ...] = (
            lambda: client.call("health", payload={"unexpected": True}),
            lambda: client.call("health", deadline_ms=99),
            lambda: client.call("health", request_id="not-a-canonical-uuid"),
            lambda: client.call("schematic.inspect_active", payload={}),
        )
        for invalid_call in invalid_calls:
            with (
                mock.patch("ads_bridge.client._validate_local_endpoint") as endpoint_validation,
                self.assertRaises(ProtocolError),
            ):
                invalid_call()
            endpoint_validation.assert_not_called()


if __name__ == "__main__":
    unittest.main()
