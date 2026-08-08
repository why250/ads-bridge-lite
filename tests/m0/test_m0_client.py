from __future__ import annotations

import socket
import subprocess
import unittest
from unittest import mock

from spikes.m0 import ads_bridge_m0_server as bridge
from spikes.m0 import m0_client


def _free_loopback_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind((m0_client.LOOPBACK_HOST, 0))
        return int(probe.getsockname()[1])


class M0ClientTests(unittest.TestCase):
    def setUp(self) -> None:
        bridge.stop_server()
        self.port = _free_loopback_port()
        self.token = bridge.generate_token()

    def tearDown(self) -> None:
        bridge.stop_server()

    def test_client_rejects_every_non_literal_loopback_host(self) -> None:
        for host in ("localhost", "::1", "0.0.0.0", "IC_Server_Local"):
            with self.subTest(host=host), self.assertRaises(ValueError):
                m0_client.M0Client(port=self.port, token=self.token, host=host)

    def test_repr_redacts_token(self) -> None:
        client = m0_client.M0Client(port=self.port, token=self.token)
        rendered = repr(client)
        self.assertNotIn(self.token, rendered)
        self.assertIn("<redacted>", rendered)

    def test_capabilities_round_trip_preserves_response_identity(self) -> None:
        started = bridge.start_server(port=self.port, token=self.token)
        client = m0_client.M0Client(port=self.port, token=self.token)
        response = client.call(
            "capabilities",
            server_instance_id=started["server_instance_id"],
        )

        self.assertEqual(200, response.http_status)
        self.assertTrue(response.ok)
        self.assertEqual("capabilities", response.envelope["operation"])
        self.assertEqual(
            started["server_instance_id"],
            response.envelope["meta"]["server_instance_id"],
        )

    def test_application_failure_is_not_misreported_as_transport_failure(self) -> None:
        bridge.start_server(port=self.port, token=self.token)
        client = m0_client.M0Client(port=self.port, token=self.token)
        response = client.call("health")

        self.assertEqual(503, response.http_status)
        self.assertFalse(response.ok)
        self.assertEqual("DISPATCHER_UNAVAILABLE", response.envelope["error"]["code"])

    def test_unauthorized_response_is_accepted_without_identity_leak(self) -> None:
        bridge.start_server(port=self.port, token=self.token)
        wrong_token = bridge.generate_token()
        client = m0_client.M0Client(port=self.port, token=wrong_token)
        response = client.call("capabilities")

        self.assertEqual(401, response.http_status)
        self.assertFalse(response.ok)
        self.assertEqual("UNAUTHORIZED", response.envelope["error"]["code"])
        self.assertIsNone(response.envelope["request_id"])
        self.assertIsNone(response.envelope["operation"])
        self.assertIsNone(response.envelope["meta"]["server_instance_id"])

    def test_closed_loopback_port_is_a_transport_error(self) -> None:
        client = m0_client.M0Client(port=self.port, token=self.token, connect_timeout=0.1)
        with self.assertRaises(m0_client.M0TransportError) as caught:
            client.call("capabilities", deadline_ms=100)
        self.assertNotIn(self.token, str(caught.exception))

    def test_client_rejects_non_registry_operation_before_network(self) -> None:
        client = m0_client.M0Client(port=self.port, token=self.token)
        with self.assertRaises(ValueError):
            client.call("python.exec")


class SshTunnelTests(unittest.TestCase):
    def test_command_is_fixed_to_loopback_on_both_ends(self) -> None:
        command = m0_client.build_ssh_tunnel_command(
            local_port=48_766,
            remote_port=48_765,
        )

        self.assertEqual("ssh", command[0])
        self.assertEqual("IC_Server_Local", command[-1])
        self.assertIn("127.0.0.1:48766:127.0.0.1:48765", command)
        self.assertNotIn("-g", command)
        self.assertNotIn("0.0.0.0", " ".join(command))
        self.assertIn("ExitOnForwardFailure=yes", command)

    def test_command_rejects_another_ssh_target(self) -> None:
        with self.assertRaises(ValueError):
            m0_client.build_ssh_tunnel_command(
                local_port=48_766,
                remote_port=48_765,
                ssh_target="another-host",
            )

    @mock.patch("spikes.m0.m0_client.socket.create_connection")
    @mock.patch("spikes.m0.m0_client.subprocess.Popen")
    def test_tunnel_start_and_stop_own_one_ssh_process(
        self,
        popen: mock.Mock,
        create_connection: mock.Mock,
    ) -> None:
        process = mock.Mock()
        process.poll.return_value = None
        process.wait.return_value = 0
        popen.return_value = process
        connection = mock.MagicMock()
        create_connection.return_value = connection

        tunnel = m0_client.SshTunnel(local_port=48_766, remote_port=48_765)
        returned = tunnel.start(timeout=0.5)
        self.assertIs(tunnel, returned)
        self.assertTrue(tunnel.running)
        popen.assert_called_once()
        self.assertFalse(popen.call_args.kwargs["shell"])
        self.assertNotIn(
            m0_client.TOKEN_ENVIRONMENT_VARIABLE,
            popen.call_args.kwargs["env"],
        )
        create_connection.assert_called_with(("127.0.0.1", 48_766), timeout=0.1)

        tunnel.stop()
        process.terminate.assert_called_once_with()
        process.kill.assert_not_called()

    @mock.patch("spikes.m0.m0_client.time.sleep")
    @mock.patch("spikes.m0.m0_client.time.monotonic", side_effect=[0.0, 0.0, 0.6])
    @mock.patch("spikes.m0.m0_client.socket.create_connection", side_effect=OSError)
    @mock.patch("spikes.m0.m0_client.subprocess.Popen")
    def test_tunnel_timeout_terminates_child(
        self,
        popen: mock.Mock,
        create_connection: mock.Mock,
        monotonic: mock.Mock,
        sleep: mock.Mock,
    ) -> None:
        process = mock.Mock()
        process.poll.return_value = None
        process.wait.return_value = 0
        popen.return_value = process
        tunnel = m0_client.SshTunnel(local_port=48_766, remote_port=48_765)

        with self.assertRaises(m0_client.SshTunnelError):
            tunnel.start(timeout=0.5)
        process.terminate.assert_called_once_with()

    @mock.patch("spikes.m0.m0_client.socket.create_connection", side_effect=OSError)
    @mock.patch("spikes.m0.m0_client.subprocess.Popen")
    def test_early_ssh_exit_returns_bounded_diagnostic(
        self,
        popen: mock.Mock,
        create_connection: mock.Mock,
    ) -> None:
        process = mock.Mock()
        process.poll.return_value = 255
        process.stderr.read.return_value = b"forwarding refused"
        popen.return_value = process
        tunnel = m0_client.SshTunnel(local_port=48_766, remote_port=48_765)

        with self.assertRaisesRegex(m0_client.SshTunnelError, "forwarding refused"):
            tunnel.start(timeout=0.5)


if __name__ == "__main__":
    unittest.main()
