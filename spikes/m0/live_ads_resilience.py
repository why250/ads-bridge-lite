"""Exercise M0 errors, deadlines, recovery, and concurrent callers live."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import http.client
import json
from uuid import uuid4

from .live_ads_smoke import REMOTE_PORT, _free_loopback_port, _read_remote_token
from .m0_client import (
    DEFAULT_SSH_TARGET,
    LOOPBACK_HOST,
    MAX_RESPONSE_BYTES,
    M0Client,
    M0ClientError,
    M0Response,
    PROTOCOL,
    SshTunnel,
)


def _response_summary(response: M0Response) -> dict[str, object]:
    error = response.envelope.get("error")
    return {
        "ok": response.ok,
        "http_status": response.http_status,
        "status": response.envelope["status"],
        "error_code": error.get("code") if isinstance(error, dict) else None,
        "execution_state": response.envelope["meta"]["execution_state"],
        "timing_ms": response.envelope["meta"]["timing_ms"],
        "server_instance_id": response.envelope["meta"]["server_instance_id"],
    }


def _raw_policy_error(
    *,
    port: int,
    token: str,
    operation: str,
    target: dict[str, str],
    payload: dict[str, object],
) -> dict[str, object]:
    """Read an expected pre-dispatch error the strict client must reject.

    The M0 server currently omits request identity when validation fails before
    its full request object is assigned.  The production client correctly
    rejects that mismatch.  This bounded helper records the server-side policy
    result without weakening the client; M1 must make both sides fully align.
    """

    request = {
        "protocol": PROTOCOL,
        "request_id": str(uuid4()),
        "operation": operation,
        "risk": "read",
        "deadline_ms": 5_000,
        "target": target,
        "payload": payload,
    }
    body = json.dumps(request, separators=(",", ":")).encode("utf-8")
    connection = http.client.HTTPConnection(LOOPBACK_HOST, port, timeout=6.0)
    try:
        connection.request(
            "POST",
            "/rpc",
            body=body,
            headers={
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json; charset=utf-8",
                "Connection": "close",
            },
        )
        response = connection.getresponse()
        response_body = response.read(MAX_RESPONSE_BYTES + 1)
        if len(response_body) > MAX_RESPONSE_BYTES:
            raise RuntimeError("expected policy error exceeded the response limit")
        envelope = json.loads(response_body.decode("utf-8", errors="strict"))
        return {
            "http_status": response.status,
            "error_code": envelope["error"]["code"],
            "execution_state": envelope["meta"]["execution_state"],
            "request_identity_present": envelope["request_id"] is not None,
        }
    finally:
        connection.close()


def main() -> int:
    token = _read_remote_token()
    local_port = _free_loopback_port()
    try:
        with SshTunnel(local_port=local_port, remote_port=REMOTE_PORT):
            client = M0Client(port=local_port, token=token)
            capabilities = client.call("capabilities")
            instance_id = capabilities.envelope["meta"]["server_instance_id"]

            unauthorized = M0Client(port=local_port, token="A" * 43).call(
                "capabilities"
            )
            stale_instance = _raw_policy_error(
                port=local_port,
                token=token,
                operation="health",
                target={"server_instance_id": str(uuid4())},
                payload={},
            )
            invalid_payload = _raw_policy_error(
                port=local_port,
                token=token,
                operation="session.inspect",
                target={"server_instance_id": instance_id},
                payload={"unexpected": True},
            )
            deadline = client.call(
                "session.inspect",
                deadline_ms=100,
                server_instance_id=instance_id,
            )
            recovery = client.call(
                "capabilities",
                server_instance_id=instance_id,
            )

            def inspect(index: int) -> dict[str, object]:
                try:
                    response = M0Client(port=local_port, token=token).call(
                        "session.inspect",
                        deadline_ms=30_000,
                        server_instance_id=instance_id,
                    )
                    return {"index": index, **_response_summary(response)}
                except M0ClientError as exc:
                    return {
                        "index": index,
                        "ok": False,
                        "client_error_type": type(exc).__name__,
                    }

            with ThreadPoolExecutor(max_workers=4) as pool:
                concurrent_calls = list(pool.map(inspect, range(4)))
    finally:
        token = ""

    checks = {
        "unauthorized_fail_closed": (
            unauthorized.http_status == 401
            and unauthorized.envelope["error"]["code"] == "UNAUTHORIZED"
            and unauthorized.envelope["meta"]["server_instance_id"] is None
        ),
        "stale_instance_rejected": (
            stale_instance["http_status"] == 409
            and stale_instance["error_code"] == "TARGET_MISMATCH"
        ),
        "invalid_payload_rejected": (
            invalid_payload["http_status"] == 400
            and invalid_payload["error_code"] == "INVALID_REQUEST"
        ),
        "deadline_bounded": (
            (
                deadline.http_status == 408
                and deadline.envelope["error"]["code"] == "DEADLINE_EXCEEDED"
                and deadline.envelope["meta"]["execution_state"]
                in {"not_started", "completion_unknown"}
            )
            or deadline.ok
        ),
        "listener_recovers_after_deadline": recovery.ok,
        "concurrent_callers_complete": (
            len(concurrent_calls) == 4
            and all(item["ok"] for item in concurrent_calls)
            and all(
                item["server_instance_id"] == instance_id
                for item in concurrent_calls
            )
        ),
    }
    result = {
        "ok": capabilities.ok and all(checks.values()),
        "transport": {
            "local_bind_host": LOOPBACK_HOST,
            "local_bind_port": local_port,
            "remote_bind_host": LOOPBACK_HOST,
            "remote_bind_port": REMOTE_PORT,
            "ssh_target": DEFAULT_SSH_TARGET,
        },
        "server_instance_id": instance_id,
        "checks": checks,
        "errors": {
            "unauthorized": _response_summary(unauthorized),
            "stale_instance": stale_instance,
            "invalid_payload": invalid_payload,
        },
        "deadline": _response_summary(deadline),
        "recovery": _response_summary(recovery),
        "concurrent_calls": concurrent_calls,
    }
    print(
        "ADS_BRIDGE_M0_ADS_RESILIENCE_RESULT="
        + json.dumps(result, ensure_ascii=False, sort_keys=True),
        flush=True,
    )
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
