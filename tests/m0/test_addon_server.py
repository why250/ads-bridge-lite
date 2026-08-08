from __future__ import annotations

import http.client
import json
import socket
import threading
import time
import unittest
from uuid import uuid4

from spikes.m0 import ads_bridge_m0_server as bridge


def _free_loopback_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind((bridge.BIND_HOST, 0))
        return int(probe.getsockname()[1])


def _rpc_body(operation: str, *, instance_id: str | None = None) -> dict[str, object]:
    payload: dict[str, object]
    if operation == "schematic.inspect_active":
        payload = {"max_items_per_section": 200, "include_parameter_values": True}
    else:
        payload = {}
    target = {} if instance_id is None else {"server_instance_id": instance_id}
    return {
        "protocol": bridge.PROTOCOL,
        "request_id": str(uuid4()),
        "operation": operation,
        "risk": "read",
        "deadline_ms": 5_000,
        "target": target,
        "payload": payload,
    }


class M0AddonServerTests(unittest.TestCase):
    def setUp(self) -> None:
        bridge.stop_server()
        self.port = _free_loopback_port()
        self.token = bridge.generate_token()

    def tearDown(self) -> None:
        bridge.stop_server()

    def _post(
        self,
        body: bytes,
        *,
        token: str | None,
        content_length: int | None = None,
    ) -> tuple[int, dict[str, object]]:
        connection = http.client.HTTPConnection(bridge.BIND_HOST, self.port, timeout=2)
        headers = {"Content-Type": "application/json", "Connection": "close"}
        if token is not None:
            headers["Authorization"] = f"Bearer {token}"
        if content_length is not None:
            headers["Content-Length"] = str(content_length)
        connection.request("POST", "/rpc", body=body, headers=headers)
        response = connection.getresponse()
        parsed = json.loads(response.read().decode("utf-8"))
        status = response.status
        connection.close()
        return status, parsed

    def test_import_has_no_listener_side_effect(self) -> None:
        self.assertEqual({"running": False}, bridge.server_status())

    def test_rejects_non_loopback_bind_and_short_token(self) -> None:
        with self.assertRaises(ValueError):
            bridge.start_server(host="0.0.0.0", port=self.port, token=self.token)
        with self.assertRaises(ValueError):
            bridge.start_server(port=self.port, token="not-enough-entropy")
        self.assertEqual({"running": False}, bridge.server_status())

    def test_start_is_loopback_only_and_duplicate_start_is_idempotent(self) -> None:
        first = bridge.start_server(port=self.port, token=self.token)
        second = bridge.start_server(port=self.port, token=self.token)

        self.assertTrue(first["running"])
        self.assertEqual(bridge.BIND_HOST, first["host"])
        self.assertEqual(self.port, first["port"])
        self.assertFalse(first["already_running"])
        self.assertTrue(second["already_running"])
        self.assertEqual(first["server_instance_id"], second["server_instance_id"])
        self.assertNotIn("token", first)
        matching_threads = [
            item for item in threading.enumerate() if item.name == "ads-bridge-m0-server"
        ]
        self.assertEqual(1, len(matching_threads))

        with socket.create_connection((bridge.BIND_HOST, self.port), timeout=1):
            pass

    def test_different_duplicate_start_is_rejected_without_replacement(self) -> None:
        first = bridge.start_server(port=self.port, token=self.token)
        with self.assertRaises(bridge.ServerAlreadyRunningError):
            bridge.start_server(port=self.port, token=bridge.generate_token())
        current = bridge.server_status()
        self.assertEqual(first["server_instance_id"], current["server_instance_id"])
        self.assertEqual(self.port, current["port"])

    def test_stop_closes_port_and_is_idempotent(self) -> None:
        bridge.start_server(port=self.port, token=self.token)
        stopped = bridge.stop_server()
        stopped_again = bridge.stop_server()

        self.assertFalse(stopped["running"])
        self.assertFalse(stopped["already_stopped"])
        self.assertTrue(stopped_again["already_stopped"])
        self.assertEqual({"running": False}, bridge.server_status())

        deadline = time.monotonic() + 1.0
        while True:
            try:
                with socket.create_connection((bridge.BIND_HOST, self.port), timeout=0.1):
                    open_port = True
            except OSError:
                open_port = False
            if not open_port or time.monotonic() >= deadline:
                break
            time.sleep(0.02)
        self.assertFalse(open_port)

    def test_clean_stop_allows_restart_on_same_port(self) -> None:
        first = bridge.start_server(port=self.port, token=self.token)
        bridge.stop_server()
        second = bridge.start_server(port=self.port, token=self.token)

        self.assertTrue(second["running"])
        self.assertFalse(second["already_running"])
        self.assertNotEqual(first["server_instance_id"], second["server_instance_id"])

    def test_auth_is_required_without_identity_leak(self) -> None:
        bridge.start_server(port=self.port, token=self.token)
        body = json.dumps(_rpc_body("capabilities")).encode("utf-8")
        status, response = self._post(body, token=None)

        self.assertEqual(401, status)
        self.assertFalse(response["ok"])
        self.assertEqual("UNAUTHORIZED", response["error"]["code"])
        self.assertIsNone(response["meta"]["server_instance_id"])
        self.assertIsNone(response["meta"]["pid"])

    def test_capabilities_exposes_exact_static_registry(self) -> None:
        started = bridge.start_server(port=self.port, token=self.token)
        request = _rpc_body("capabilities", instance_id=started["server_instance_id"])
        body = json.dumps(request).encode("utf-8")
        status, response = self._post(body, token=self.token)

        self.assertEqual(200, status)
        self.assertTrue(response["ok"])
        self.assertEqual(
            {
                "health",
                "capabilities",
                "session.inspect",
                "schematic.inspect_active",
            },
            {item["name"] for item in response["data"]["operations"]},
        )
        self.assertTrue(response["data"]["security"]["loopback_only"])
        self.assertFalse(response["data"]["security"]["raw_python"])
        self.assertFalse(response["data"]["dispatcher"]["available"])

    def test_dispatcher_operations_fail_closed(self) -> None:
        bridge.start_server(port=self.port, token=self.token)
        body = json.dumps(_rpc_body("health")).encode("utf-8")
        status, response = self._post(body, token=self.token)

        self.assertEqual(503, status)
        self.assertFalse(response["ok"])
        self.assertEqual("DISPATCHER_UNAVAILABLE", response["error"]["code"])
        self.assertEqual("not_started", response["meta"]["execution_state"])

    def test_unknown_operation_and_duplicate_json_key_are_rejected(self) -> None:
        bridge.start_server(port=self.port, token=self.token)
        unknown = json.dumps(_rpc_body("not.allowed")).encode("utf-8")
        status, response = self._post(unknown, token=self.token)
        self.assertEqual(400, status)
        self.assertEqual("OPERATION_NOT_ALLOWED", response["error"]["code"])

        duplicate = (
            b'{"protocol":"ads-bridge/1","protocol":"ads-bridge/1",'
            b'"request_id":"8ae65965-e735-4a22-b23e-9c62cd0b2201",'
            b'"operation":"capabilities","risk":"read","deadline_ms":5000,'
            b'"target":{},"payload":{}}'
        )
        status, response = self._post(duplicate, token=self.token)
        self.assertEqual(400, status)
        self.assertEqual("INVALID_JSON", response["error"]["code"])

    def test_declared_oversize_body_is_rejected_before_read(self) -> None:
        bridge.start_server(port=self.port, token=self.token)
        status, response = self._post(
            b"{}",
            token=self.token,
            content_length=bridge.MAX_REQUEST_BYTES + 1,
        )
        self.assertEqual(413, status)
        self.assertEqual("PAYLOAD_TOO_LARGE", response["error"]["code"])


if __name__ == "__main__":
    unittest.main()
