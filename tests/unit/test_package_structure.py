"""Acceptance tests for the formal package and import boundary."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tomllib
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SOURCE_ROOT = PROJECT_ROOT / "src"
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

import ads_bridge  # noqa: E402


class PackageStructureTests(unittest.TestCase):
    """Verify metadata, public API, typing marker, and side-effect-free import."""

    def test_public_api_is_explicit_and_minimal(self) -> None:
        self.assertEqual(
            ads_bridge.__all__,
            [
                "ADS_2025_LAYOUT",
                "ADS_2025_LAYOUT_ID",
                "Ads2025AdapterError",
                "Ads2025DesignAdapter",
                "AdsCatalogReader",
                "AdsClient",
                "AdsReadClient",
                "AdsReadFacade",
                "AdsParameterClient",
                "AdsSdk",
                "AdsRuntimeLayout",
                "AdsRuntimeResolution",
                "AdsRuntimeResolver",
                "AtomicParameterWriteReconciliationStore",
                "AdsSchematicReader",
                "AdsSchematicTargetResolver",
                "AdsSessionReader",
                "AdsBoundaryEvidence",
                "AdsBoundaryScope",
                "AdsBoundaryVerification",
                "ADS_BOUNDARY_EVIDENCE_SCHEMA",
                "BridgeError",
                "BridgeProfile",
                "BridgeRuntimeState",
                "ADDON_NAME",
                "CATALOG_LISTING_SCHEMA",
                "CATALOG_PAGE_SCHEMA",
                "CHANGE_PREVIEW_SCHEMA",
                "CapabilityReport",
                "CatalogEntry",
                "CatalogFilter",
                "CatalogLevel",
                "CatalogListing",
                "CatalogPage",
                "CatalogPageRequest",
                "CatalogReadError",
                "CatalogReadErrorCode",
                "CatalogReader",
                "CatalogReference",
                "ChangePreview",
                "ChangePreviewError",
                "ChangePreviewErrorCode",
                "ChangePreviewService",
                "ChangeSaveImpact",
                "ConfigurationDiscovery",
                "ConfigurationError",
                "ConfigurationSource",
                "ConfigurationValueSource",
                "DEFAULT_CLIENT_ID",
                "DEFAULT_DESIGN_POLICY",
                "DEFAULT_OPERATION_REGISTRY",
                "DeploymentBundle",
                "DeploymentError",
                "DeploymentErrorCode",
                "DeploymentManager",
                "DeploymentResult",
                "DeploymentState",
                "DesignPolicyHook",
                "DesignRiskClass",
                "DispatcherCapability",
                "ErrorCategory",
                "ErrorLayer",
                "EndpointUnavailableError",
                "ExecutionResult",
                "ExecutionState",
                "ExecutionStatus",
                "ForwardingError",
                "ForwardingErrorCode",
                "GuiCallbackHandle",
                "HostCallBoundary",
                "HostCallDisposition",
                "HostCallState",
                "HostCallReceipt",
                "InMemoryParameterWriteReconciliationGate",
                "ForwardedAdsClient",
                "HealthReport",
                "HealthState",
                "InstancePinSnapshot",
                "InstanceSnapshot",
                "InstallRootMetadata",
                "LIFECYCLE_SCHEMA",
                "LOADER_INSTALL_SCHEMA",
                "LifecycleError",
                "LifecycleErrorCode",
                "LifecycleManager",
                "LifecycleReport",
                "LifecycleState",
                "LoaderArtifact",
                "LoaderInstallError",
                "LoaderInstallErrorCode",
                "LoaderInstallReport",
                "LoaderInstallState",
                "LoaderInstaller",
                "LoaderLayout",
                "LocalPortForward",
                "LocalStatusReport",
                "LocalStatusState",
                "MANUAL_ATTACH_SCHEMA",
                "MAX_PARAMETER_ENUM_VALUES",
                "MAX_PARAMETER_RECONCILIATION_BYTES",
                "MAX_PARAMETER_RECONCILIATION_ENTRIES",
                "MAX_PARAMETER_NAME_CODEPOINTS",
                "MAX_PARAMETER_UNITS",
                "MAX_PARAMETER_VALUE_CODEPOINTS",
                "MAX_CATALOG_ITEMS",
                "MAX_CATALOG_NAME_CODEPOINTS",
                "MAX_CATALOG_SCAN_ITEMS",
                "MAX_CURSOR_CODEPOINTS",
                "MAX_FILTER_CODEPOINTS",
                "MAX_LAYOUT_ID_CODEPOINTS",
                "MAX_PAGE_BYTES",
                "MAX_SCHEMATIC_SCAN_ITEMS",
                "MAX_SCHEMATIC_TEXT_CODEPOINTS",
                "MAX_RELATIVE_CANDIDATES",
                "MAX_SNAPSHOT_TEXT_CODEPOINTS",
                "MAX_TARGET_CANDIDATE_WINDOWS",
                "MAX_WINDOW_TYPE_CODE",
                "MAX_VERSION_FILE_BYTES",
                "MainThreadDispatcher",
                "NetSnapshot",
                "NormalizedParameterValue",
                "OperationHandler",
                "PROTOCOL",
                "OperationRegistry",
                "OperationPolicy",
                "OperationSpec",
                "OldValueReReadDisposition",
                "PAGE_CURSOR_SCHEMA",
                "PARAMETER_CHANGE_SCHEMA",
                "PARAMETER_RECONCILIATION_SCHEMA",
                "PARAMETER_STATE_SCHEMA",
                "PARAMETER_WRITE_OPERATION",
                "PARAMETER_WRITE_RESULT_SCHEMA",
                "POLICY_DECISION_SCHEMA",
                "PageSummary",
                "ParameterOwnerKind",
                "ParameterConstraint",
                "ParameterApplyResult",
                "ParameterCallResult",
                "ParameterConstraintRegistry",
                "ParameterSnapshot",
                "ParameterState",
                "ParameterStateView",
                "ParameterTarget",
                "ParameterValidationError",
                "ParameterValidationErrorCode",
                "ParameterValidator",
                "ParameterValueKind",
                "ParameterPreviewVerifier",
                "ParameterReconciliationStoreError",
                "ParameterWriteAdapter",
                "ParameterWriteCallFailed",
                "ParameterWriteCompletionUnknown",
                "ParameterWriteErrorCode",
                "ParameterWriteExecutor",
                "ParameterWriteReconciliationGate",
                "ParameterWriteReconciliationStore",
                "ParameterWriteRequest",
                "ParameterWriteResult",
                "PaginationError",
                "PaginationErrorCode",
                "PolicyAuditField",
                "PolicyDecision",
                "PolicyDenialCode",
                "PolicyEvidence",
                "PolicyTargetKind",
                "PreconditionKind",
                "ProfileSelectionSource",
                "ProtocolError",
                "ReadResponseError",
                "ReadResult",
                "RECOVERY_STATE_SCHEMA",
                "RELEASE_RUNTIME_SCHEMA",
                "ReleaseRuntime",
                "RecoveryRequirement",
                "RecoveryState",
                "RequestEnvelope",
                "ResolvedSchematicTarget",
                "RemoteProcessIdentity",
                "RiskLevel",
                "RollbackDisposition",
                "ResponseProtocolError",
                "RuntimeStateInspection",
                "RuntimeStateInspector",
                "RuntimeStateStatus",
                "RuntimeAvailability",
                "RuntimeCandidateFailure",
                "RuntimeCandidateFailureCode",
                "RuntimeCapability",
                "RuntimeCapabilityResolution",
                "RuntimeCapabilitySpec",
                "RuntimeFileMetadata",
                "RuntimeRootError",
                "RuntimeRootErrorCode",
                "RuntimeVersionFailureCode",
                "RuntimeVersionResolution",
                "SSHCommandResult",
                "SSHRunner",
                "SSHTransportError",
                "SSHTransportErrorCode",
                "SCHEMATIC_SNAPSHOT_SCHEMA",
                "SCHEMATIC_PAGE_SCHEMA",
                "SCHEMATIC_WINDOW_TYPE_CODE",
                "SESSION_SNAPSHOT_SCHEMA",
                "SIMULATOR_RUNTIME_SCHEMA",
                "SchematicReader",
                "SchematicReadError",
                "SchematicReadErrorCode",
                "SchematicFilter",
                "SchematicPage",
                "SchematicPageRequest",
                "SchematicSnapshot",
                "SchematicTargetResolver",
                "SdkResponseError",
                "SessionSnapshot",
                "SessionReadError",
                "SessionReadErrorCode",
                "StateError",
                "StateErrorCode",
                "StateLayout",
                "StateStore",
                "SnapshotReadReceipt",
                "ServerOwnedParameterPreviewVerifier",
                "TARGET_CANDIDATES_SCHEMA",
                "TARGET_RESOLUTION_SCHEMA",
                "TRANSACTION_STATE_SCHEMA",
                "TargetCandidate",
                "TargetResolutionError",
                "TargetResolutionErrorCode",
                "TargetSelection",
                "TransactionState",
                "UNKNOWN_ADS_BOUNDARY_EVIDENCE",
                "UnitConversion",
                "ValidatedParameterChange",
                "WRITE_BOUNDARY_SCHEMA",
                "WRITE_STAGE_ORDER",
                "WINDOW_TYPE_NAMES",
                "WindowSnapshot",
                "WorkspaceSnapshot",
                "WriteBoundary",
                "WriteOutcome",
                "WriteStage",
                "WriteStageState",
                "WriteStageStatus",
                "__version__",
                "addon_status",
                "build_deployment_bundle",
                "build_loader_artifact",
                "canonical_window_type_name",
                "classify_error",
                "create_ads2025_read_facade",
                "create_ads2025_runtime",
                "decode_request",
                "discover_configuration",
                "encode_request",
                "encode_result",
                "load_profile",
                "iter_available_files",
                "manual_attach_readonly",
                "manual_attach_m4_parameter_fixture",
                "manual_attach_raw_demo",
                "new_request_id",
                "paginate_catalog",
                "paginate_schematic",
                "probe_qt_capability",
                "queue_gui_callback",
                "replace_addon_handlers",
                "probe_local_status",
                "start_addon",
                "stop_addon",
            ],
        )
        self.assertEqual(ads_bridge.__version__, "0.1.0.dev0")

    def test_project_metadata_matches_package_and_has_no_runtime_dependencies(self) -> None:
        with (PROJECT_ROOT / "pyproject.toml").open("rb") as stream:
            configuration = tomllib.load(stream)

        project = configuration["project"]
        self.assertEqual(project["name"], "ads-bridge-lite")
        self.assertEqual(project["version"], ads_bridge.__version__)
        self.assertEqual(project["requires-python"], ">=3.11")
        self.assertEqual(project["dependencies"], [])
        self.assertEqual(project["scripts"], {"ads-bridge": "ads_bridge.cli:main"})
        self.assertEqual(configuration["tool"]["setuptools"]["package-dir"], {"": "src"})

    def test_package_contains_only_expected_source_files(self) -> None:
        package_files = {
            path.relative_to(SOURCE_ROOT / "ads_bridge").as_posix()
            for path in (SOURCE_ROOT / "ads_bridge").iterdir()
            if path.is_file()
        }

        self.assertEqual(
            package_files,
            {
                "__init__.py",
                "_json.py",
                "_request_cache.py",
                "_version.py",
                "addon.py",
                "ads2025.py",
                "ads2025_parameter_write.py",
                "catalog.py",
                "change_preview.py",
                "client.py",
                "cli.py",
                "config.py",
                "deployment.py",
                "dataset.py",
                "errors.py",
                "forwarding.py",
                "facade.py",
                "lifecycle.py",
                "loader_install.py",
                "loader_template.py",
                "m4_parameter_fixture.py",
                "m4_myworkspace_target.py",
                "manual_attach.py",
                "dispatcher.py",
                "operations.py",
                "paging.py",
                "parameter_validation.py",
                "parameter_reconciliation.py",
                "parameter_service.py",
                "parameter_handler.py",
                "parameter_write.py",
                "policy.py",
                "protocol.py",
                "py.typed",
                "reports.py",
                "results.py",
                "runtime.py",
                "schema.py",
                "schematic.py",
                "sdk.py",
                "script_execution.py",
                "simulator_environment.py",
                "simulator_runtime.py",
                "snapshots.py",
                "ssh.py",
                "state.py",
                "status.py",
                "targeting.py",
                "write_boundary.py",
            },
        )

    def test_fresh_import_has_no_network_process_or_file_write_side_effect(self) -> None:
        audit_script = r"""
import json
import os
import sys
import threading

events = []
write_flags = os.O_WRONLY | os.O_RDWR | os.O_APPEND | os.O_CREAT | os.O_TRUNC

def audit(event, arguments):
    if event == "open":
        mode = arguments[1]
        flags = arguments[2]
        mode_writes = isinstance(mode, str) and any(marker in mode for marker in "wax+")
        flag_writes = isinstance(flags, int) and bool(flags & write_flags)
        if mode_writes or flag_writes:
            events.append(event)
    elif event in {
        "socket.bind",
        "socket.connect",
        "socket.getaddrinfo",
        "subprocess.Popen",
        "os.system",
        "os.mkdir",
        "os.remove",
        "os.rename",
        "os.rmdir",
    }:
        events.append(event)

before_threads = threading.active_count()
sys.addaudithook(audit)
import ads_bridge
after_threads = threading.active_count()
print(json.dumps({
    "events": events,
    "before_threads": before_threads,
    "after_threads": after_threads,
    "version": ads_bridge.__version__,
}, sort_keys=True))
"""
        environment = os.environ.copy()
        environment["PYTHONPATH"] = str(SOURCE_ROOT)
        environment["PYTHONDONTWRITEBYTECODE"] = "1"
        completed = subprocess.run(
            [sys.executable, "-W", "error", "-c", audit_script],
            cwd=PROJECT_ROOT,
            env=environment,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="strict",
            timeout=15,
            check=False,
        )

        self.assertEqual(completed.returncode, 0, completed.stderr)
        result = json.loads(completed.stdout)
        self.assertEqual(result["events"], [])
        self.assertEqual(result["before_threads"], result["after_threads"])
        self.assertEqual(result["version"], ads_bridge.__version__)


if __name__ == "__main__":
    unittest.main()
