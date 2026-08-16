"""Linux-only corruption and CAS probe for the standalone M4 loader trust root."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path, PurePosixPath
from types import ModuleType


def _canonical(value: object) -> bytes:
    return (
        json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":")) + "\n"
    ).encode()


def _file_record(path: str, content: bytes) -> dict[str, object]:
    return {"path": path, "size_bytes": len(content), "sha256": hashlib.sha256(content).hexdigest(), "mode": 0o600}


def _deployment_file_record(path: str, content: bytes) -> dict[str, object]:
    return {"mode": "0600", "path": path, "sha256": hashlib.sha256(content).hexdigest(), "size_bytes": len(content)}


def _deployment_json(value: object) -> bytes:
    return (json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":")) + "\n").encode("ascii")


def _package_digest(package_source: Path) -> str:
    entries = sorted(package_source.iterdir(), key=lambda path: path.name)
    if not entries or any(not path.is_file() or path.is_symlink() for path in entries):
        raise RuntimeError("probe package source must be a non-empty flat regular-file directory")
    records = [_deployment_file_record(f"ads_bridge/{path.name}", path.read_bytes()) for path in entries]
    return hashlib.sha256(_deployment_json({"schema": "ads-bridge-file-set/1", "files": records})).hexdigest()


def _materialize_release(
    package_source: Path,
    release_root: Path,
    *,
    release_sha256: str,
    profile_scope: str,
    client_id: str,
) -> None:
    entries = sorted(package_source.iterdir(), key=lambda path: path.name)
    if not entries or any(not path.is_file() or path.is_symlink() for path in entries):
        raise RuntimeError("probe package source must be a non-empty flat regular-file directory")
    files = [(path, path.read_bytes()) for path in entries]
    records = [_deployment_file_record(f"ads_bridge/{path.name}", content) for path, content in files]
    calculated = _package_digest(package_source)
    if calculated != release_sha256:
        raise RuntimeError("probe package source does not match the expected release digest")

    package_root = release_root / "ads_bridge"
    package_root.mkdir(parents=True, mode=0o700)
    for source, content in files:
        target = package_root / source.name
        target.write_bytes(content)
        os.chmod(target, 0o600)
    manifest = {
        "schema": "ads-bridge-deployment/1",
        "bundle_sha256": release_sha256,
        "client_id": client_id,
        "profile_scope": profile_scope,
        "release_id": release_root.name,
        "files": records,
    }
    manifest_path = release_root / "manifest.json"
    manifest_path.write_bytes(_deployment_json(manifest))
    os.chmod(manifest_path, 0o600)


def _private_tree(root: Path) -> None:
    for path in sorted(root.rglob("*")):
        os.chmod(path, 0o700 if path.is_dir() else 0o600)


def _load_module(source: Path) -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "ads_bridge_loader_probe",
        source,
        submodule_search_locations=[str(source.parent)],
    )
    if spec is None or spec.loader is None:
        raise RuntimeError("loader probe module spec is unavailable")
    module = importlib.util.module_from_spec(spec)
    saved_dont_write_bytecode = sys.dont_write_bytecode
    sys.dont_write_bytecode = False
    try:
        spec.loader.exec_module(module)
    finally:
        sys.dont_write_bytecode = saved_dont_write_bytecode
    return module


def _installer_checks(package_source: Path, release_sha256: str, client_id: str) -> dict[str, bool]:
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(package_source.parent))
    import ads_bridge.loader_install as loader_install_module
    from ads_bridge.config import (
        BridgeProfile,
        ConfigurationDiscovery,
        ConfigurationSource,
        ProfileSelectionSource,
    )
    from ads_bridge.loader_install import LoaderInstaller, LoaderInstallError, LoaderInstallState
    from ads_bridge.ssh import SSHCommandResult, SSHRunner

    checks: dict[str, bool] = {}
    with tempfile.TemporaryDirectory(prefix="ads-bridge-m4-installer-") as temporary:
        root = Path(temporary)
        remote_root = root / "remote"
        fake_home = root / "home"
        remote_root.mkdir(mode=0o700)
        fake_home.mkdir(mode=0o700)
        addon_config_root = fake_home / "hpeesof" / "config"
        addon_config_root.mkdir(parents=True, mode=0o755)
        os.chmod(addon_config_root.parent, 0o755)
        os.chmod(addon_config_root, 0o755)
        profile = BridgeProfile(
            name=None,
            ssh_target="local-probe",
            remote_user="userone",
            remote_root=PurePosixPath(str(remote_root)),
            config=ConfigurationDiscovery(path=None, source=ConfigurationSource.NONE),
            selection_source=ProfileSelectionSource.DEFAULT,
            value_sources={},
        )
        client_root = remote_root / "profiles" / profile.scope_key / "clients" / client_id
        (client_root / "staging").mkdir(parents=True, mode=0o700)
        releases_root = client_root / "releases"
        releases_root.mkdir(mode=0o700)
        release_target = releases_root / f"sha256-{release_sha256[:24]}"
        _materialize_release(
            package_source,
            release_target,
            release_sha256=release_sha256,
            profile_scope=profile.scope_key,
            client_id=client_id,
        )
        migration_package = root / "migration-package"
        migration_package.mkdir(mode=0o700)
        for source in sorted(package_source.iterdir(), key=lambda path: path.name):
            if not source.is_file() or source.is_symlink():
                raise RuntimeError("probe package source must remain flat and regular")
            target = migration_package / source.name
            target.write_bytes(source.read_bytes())
            os.chmod(target, 0o600)
        migration_version = migration_package / "_version.py"
        migration_version.write_bytes(migration_version.read_bytes() + b"\n# offline migration release\n")
        migration_release_sha256 = _package_digest(migration_package)
        migration_release_target = releases_root / f"sha256-{migration_release_sha256[:24]}"
        _materialize_release(
            migration_package,
            migration_release_target,
            release_sha256=migration_release_sha256,
            profile_scope=profile.scope_key,
            client_id=client_id,
        )
        _private_tree(remote_root)

        class _LocalRunner(SSHRunner):
            def __init__(self) -> None:
                self.fake_profile = profile
                self.ads_running = False
                self.fail_replacement_publish = False
                self.fail_manifest_publish = False
                self.fail_activation_publish = False
                self.fail_activation_backup_remove = False

            @property
            def profile(self) -> BridgeProfile:
                return self.fake_profile

            def run(
                self,
                remote_argv: tuple[str, ...],
                *,
                input_bytes: bytes | None = None,
                timeout_seconds: float = 30.0,
                output_limit_bytes: int = 1024 * 1024,
            ) -> SSHCommandResult:
                del output_limit_bytes
                if remote_argv == ("id", "-u"):
                    return SSHCommandResult(0, f"{os.getuid()}\n".encode(), b"", 0.0)
                if remote_argv[:2] == ("getent", "passwd"):
                    record = f"userone:x:{os.getuid()}:{os.getgid()}:Probe:{fake_home}:/bin/sh\n".encode()
                    return SSHCommandResult(0, record, b"", 0.0)
                if remote_argv and remote_argv[0] == "pgrep":
                    return SSHCommandResult(0 if self.ads_running else 1, b"", b"", 0.0)
                if (
                    self.fail_replacement_publish
                    and remote_argv[:4] == ("mv", "-T", "-n", "--")
                    and remote_argv[4].endswith(".replacement")
                    and remote_argv[5].endswith("/hpeesof/config/eesof_addons.xml")
                ):
                    self.fail_replacement_publish = False
                    return SSHCommandResult(1, b"", b"injected publish failure", 0.0)
                if (
                    self.fail_manifest_publish
                    and remote_argv[:4] == ("mv", "-T", "-n", "--")
                    and remote_argv[5].endswith("/loader/manifest.json")
                ):
                    self.fail_manifest_publish = False
                    return SSHCommandResult(1, b"", b"injected manifest publish failure", 0.0)
                if (
                    self.fail_activation_publish
                    and remote_argv[:4] == ("mv", "-T", "-n", "--")
                    and remote_argv[4].endswith(".replacement")
                    and remote_argv[5].endswith("/runtime/activation.json")
                ):
                    self.fail_activation_publish = False
                    return SSHCommandResult(1, b"", b"injected activation publish failure", 0.0)
                if (
                    self.fail_activation_backup_remove
                    and remote_argv[:2] == ("rm", "--")
                    and "/runtime/.activation.json-" in remote_argv[2]
                    and remote_argv[2].endswith(".backup")
                ):
                    self.fail_activation_backup_remove = False
                    return SSHCommandResult(1, b"", b"injected activation backup cleanup failure", 0.0)
                completed = subprocess.run(
                    remote_argv,
                    input=input_bytes,
                    capture_output=True,
                    timeout=timeout_seconds,
                    check=False,
                )
                return SSHCommandResult(completed.returncode, completed.stdout, completed.stderr, 0.0)

        runner = _LocalRunner()
        installer = LoaderInstaller(
            runner,
            client_id=client_id,
            source_file=package_source / "loader_template.py",
        )
        installed = installer.install(initial_release_sha256=release_sha256)
        checked = installer.check()
        repeated = installer.install(initial_release_sha256=release_sha256)
        checks["installer_round_trip"] = (
            installed.state is LoaderInstallState.INSTALLED
            and checked.state is LoaderInstallState.CHECKED
            and repeated.state is LoaderInstallState.ALREADY_INSTALLED
        )
        loader_package = client_root / "loader" / "ads_bridge_loader"
        checks["loader_package_read_only"] = stat.S_IMODE(loader_package.stat().st_mode) == 0o500
        addon_xml_path = fake_home / "hpeesof" / "config" / "eesof_addons.xml"
        enabled_xml = addon_xml_path.read_bytes()
        checks["startup_file_is_python"] = (
            f'FilePath="{client_root / "loader" / "ads_bridge_loader" / "__init__.py"}"'.encode() in enabled_xml
        )
        disabled_xml = enabled_xml.replace(b'Enabled="1"', b'Enabled="0"')

        runner.ads_running = True
        try:
            installer.disable()
        except LoaderInstallError:
            checks["running_ads_blocks_disable"] = addon_xml_path.read_bytes() == enabled_xml
        runner.ads_running = False
        runner.fail_replacement_publish = True
        try:
            installer.disable()
        except LoaderInstallError:
            config_entries = sorted(path.name for path in addon_config_root.iterdir())
            checks["disable_publish_failure_restores"] = (
                addon_xml_path.read_bytes() == enabled_xml and config_entries == ["eesof_addons.xml"]
            )
        disabled_report = installer.disable()
        disabled_checked = installer.check()
        disabled_repeated = installer.disable()
        checks["exact_disable_idempotent"] = (
            disabled_report.state is LoaderInstallState.DISABLED
            and disabled_checked.state is LoaderInstallState.DISABLED
            and disabled_repeated.state is LoaderInstallState.DISABLED
            and addon_xml_path.read_bytes() == disabled_xml
        )
        installer.install(initial_release_sha256=release_sha256)

        addon_xml_path.write_bytes(disabled_xml)
        disabled = installer.check()
        repaired_disabled = installer.install(initial_release_sha256=release_sha256)
        checks["disabled_registration_repaired"] = (
            disabled.state is LoaderInstallState.DISABLED
            and repaired_disabled.state is LoaderInstallState.REPAIRED
            and addon_xml_path.read_bytes() == enabled_xml
        )

        legacy_disabled_xml = disabled_xml.replace(
            str(client_root / "loader" / "ads_bridge_loader" / "__init__.py").encode(),
            str(client_root / "loader" / "ads_bridge_loader").encode(),
        )
        addon_xml_path.write_bytes(legacy_disabled_xml)
        try:
            installer.check()
        except LoaderInstallError:
            checks["legacy_registration_check_rejected"] = addon_xml_path.read_bytes() == legacy_disabled_xml
        repaired_legacy = installer.install(initial_release_sha256=release_sha256)
        checks["legacy_registration_repaired"] = (
            repaired_legacy.state is LoaderInstallState.REPAIRED and addon_xml_path.read_bytes() == enabled_xml
        )
        addon_xml_path.write_bytes(disabled_xml)
        runner.fail_replacement_publish = True
        try:
            installer.install(initial_release_sha256=release_sha256)
        except LoaderInstallError:
            config_entries = sorted(path.name for path in addon_config_root.iterdir())
            checks["repair_publish_failure_restores"] = (
                addon_xml_path.read_bytes() == disabled_xml and config_entries == ["eesof_addons.xml"]
            )
        installer.install(initial_release_sha256=release_sha256)
        checks["vendor_directory_modes_preserved"] = (
            stat.S_IMODE(addon_config_root.parent.stat().st_mode) == 0o755
            and stat.S_IMODE(addon_config_root.stat().st_mode) == 0o755
        )

        runtime_root = client_root / "runtime"
        startup_path = runtime_root / "startup.json"
        startup_state = {
            "schema": "ads-bridge-startup-state/1",
            "loader_version": "1",
            "profile_scope": profile.scope_key,
            "client_id": client_id,
            "phase": "ready",
            "process_id": os.getpid(),
            "setup_thread_id": 1001,
            "gui_thread_id": 1002,
            "startup_generation": 1,
            "startup_release_sha256": release_sha256,
            "error_code": None,
        }
        startup_path.write_bytes(_canonical(startup_state))
        os.chmod(startup_path, 0o600)
        startup_checked = installer.check()
        checks["startup_state_reported"] = (
            startup_checked.startup_phase == "ready"
            and startup_checked.startup_process_id == os.getpid()
            and startup_checked.startup_gui_thread_id == 1002
        )
        invalid_startup = dict(startup_state)
        invalid_startup["error_code"] = "UNKNOWN"
        startup_path.write_bytes(_canonical(invalid_startup))
        try:
            installer.check()
        except LoaderInstallError:
            checks["invalid_startup_rejected"] = startup_path.read_bytes() == _canonical(invalid_startup)
        startup_path.write_bytes(_canonical(startup_state))

        loader_init = loader_package / "__init__.py"
        loader_manifest_path = client_root / "loader" / "manifest.json"
        current_loader_source = loader_init.read_bytes()
        current_loader_manifest = loader_manifest_path.read_bytes()
        legacy_loader_source = b'"""Synthetic frozen prior loader for the offline upgrade probe."""\n'
        legacy_bytecode_name = "__init__.cpython-312.pyc"
        legacy_bytecode = b"synthetic exact prior bytecode\0"
        config_bytes = (loader_package / "config.json").read_bytes()
        legacy_manifest = _canonical(
            {
                "schema": "ads-bridge-loader-manifest/1",
                "loader_version": "1",
                "profile_scope": profile.scope_key,
                "client_id": client_id,
                "files": [
                    _file_record("ads_bridge_loader/__init__.py", legacy_loader_source),
                    _file_record("ads_bridge_loader/config.json", config_bytes),
                ],
            }
        )
        os.chmod(loader_package, 0o700)
        loader_init.write_bytes(legacy_loader_source)
        loader_manifest_path.write_bytes(legacy_manifest)
        legacy_cache = loader_package / "__pycache__"
        legacy_cache.mkdir(mode=0o755)
        (legacy_cache / legacy_bytecode_name).write_bytes(legacy_bytecode)
        os.chmod(legacy_cache / legacy_bytecode_name, 0o600)
        prior_allowlist = loader_install_module._KNOWN_LEGACY_LOADER_SHA256
        prior_bytecode_allowlist = loader_install_module._KNOWN_LEGACY_BYTECODE
        loader_install_module._KNOWN_LEGACY_LOADER_SHA256 = frozenset(
            {hashlib.sha256(legacy_loader_source).hexdigest()}
        )
        loader_install_module._KNOWN_LEGACY_BYTECODE = frozenset(
            {(legacy_bytecode_name, hashlib.sha256(legacy_bytecode).hexdigest())}
        )
        try:
            upgraded = installer.install(initial_release_sha256=release_sha256)
        finally:
            loader_install_module._KNOWN_LEGACY_LOADER_SHA256 = prior_allowlist
            loader_install_module._KNOWN_LEGACY_BYTECODE = prior_bytecode_allowlist
        checks["known_loader_upgrade"] = (
            upgraded.state is LoaderInstallState.UPGRADED
            and loader_init.read_bytes() == current_loader_source
            and loader_manifest_path.read_bytes() == current_loader_manifest
            and stat.S_IMODE(loader_package.stat().st_mode) == 0o500
            and not legacy_cache.exists()
            and not any(path.name.startswith(".ads_bridge_loader-") for path in client_root.iterdir())
        )

        os.chmod(loader_package, 0o700)
        loader_init.write_bytes(legacy_loader_source)
        loader_manifest_path.write_bytes(legacy_manifest)
        legacy_cache.mkdir(mode=0o755)
        (legacy_cache / legacy_bytecode_name).write_bytes(legacy_bytecode)
        os.chmod(legacy_cache / legacy_bytecode_name, 0o600)
        loader_install_module._KNOWN_LEGACY_LOADER_SHA256 = frozenset(
            {hashlib.sha256(legacy_loader_source).hexdigest()}
        )
        loader_install_module._KNOWN_LEGACY_BYTECODE = frozenset(
            {(legacy_bytecode_name, hashlib.sha256(legacy_bytecode).hexdigest())}
        )
        runner.fail_manifest_publish = True
        try:
            installer.install(initial_release_sha256=release_sha256)
        except LoaderInstallError:
            checks["loader_upgrade_failure_restores"] = (
                loader_init.read_bytes() == legacy_loader_source
                and loader_manifest_path.read_bytes() == legacy_manifest
                and stat.S_IMODE(loader_package.stat().st_mode) == 0o700
                and (legacy_cache / legacy_bytecode_name).read_bytes() == legacy_bytecode
                and not any(path.name.startswith(".ads_bridge_loader-") for path in client_root.iterdir())
            )
        finally:
            loader_install_module._KNOWN_LEGACY_LOADER_SHA256 = prior_allowlist
            loader_install_module._KNOWN_LEGACY_BYTECODE = prior_bytecode_allowlist

        (legacy_cache / legacy_bytecode_name).write_bytes(b"unknown bytecode")
        loader_install_module._KNOWN_LEGACY_LOADER_SHA256 = frozenset(
            {hashlib.sha256(legacy_loader_source).hexdigest()}
        )
        loader_install_module._KNOWN_LEGACY_BYTECODE = frozenset(
            {(legacy_bytecode_name, hashlib.sha256(legacy_bytecode).hexdigest())}
        )
        try:
            try:
                installer.install(initial_release_sha256=release_sha256)
            except LoaderInstallError:
                checks["unknown_loader_cache_digest_rejected"] = loader_init.read_bytes() == legacy_loader_source

            cached_bytecode = legacy_cache / legacy_bytecode_name
            cached_bytecode.write_bytes(legacy_bytecode)
            unknown_cache_name = legacy_cache / "unexpected.cpython-312.pyc"
            cached_bytecode.rename(unknown_cache_name)
            try:
                installer.install(initial_release_sha256=release_sha256)
            except LoaderInstallError:
                checks["unknown_loader_cache_name_rejected"] = loader_init.read_bytes() == legacy_loader_source
            unknown_cache_name.rename(cached_bytecode)

            os.chmod(cached_bytecode, 0o644)
            try:
                installer.install(initial_release_sha256=release_sha256)
            except LoaderInstallError:
                checks["unknown_loader_cache_file_mode_rejected"] = loader_init.read_bytes() == legacy_loader_source
            os.chmod(cached_bytecode, 0o600)

            os.chmod(legacy_cache, 0o700)
            try:
                installer.install(initial_release_sha256=release_sha256)
            except LoaderInstallError:
                checks["unknown_loader_cache_directory_mode_rejected"] = (
                    loader_init.read_bytes() == legacy_loader_source
                )
            os.chmod(legacy_cache, 0o755)
        finally:
            loader_install_module._KNOWN_LEGACY_LOADER_SHA256 = prior_allowlist
            loader_install_module._KNOWN_LEGACY_BYTECODE = prior_bytecode_allowlist
        shutil.rmtree(legacy_cache)
        loader_init.write_bytes(current_loader_source)
        loader_manifest_path.write_bytes(current_loader_manifest)
        os.chmod(loader_package, 0o500)

        locked_loader_source = b'"""Synthetic frozen locked loader for the offline upgrade probe."""\n'
        locked_manifest = _canonical(
            {
                "schema": "ads-bridge-loader-manifest/1",
                "loader_version": "1",
                "profile_scope": profile.scope_key,
                "client_id": client_id,
                "files": [
                    _file_record("ads_bridge_loader/__init__.py", locked_loader_source),
                    _file_record("ads_bridge_loader/config.json", config_bytes),
                ],
            }
        )
        os.chmod(loader_package, 0o700)
        loader_init.write_bytes(locked_loader_source)
        loader_manifest_path.write_bytes(locked_manifest)
        os.chmod(loader_package, 0o500)
        prior_locked_allowlist = loader_install_module._KNOWN_LOCKED_LOADER_SHA256
        loader_install_module._KNOWN_LOCKED_LOADER_SHA256 = frozenset(
            {hashlib.sha256(locked_loader_source).hexdigest()}
        )
        try:
            locked_upgraded = installer.install(initial_release_sha256=release_sha256)
        finally:
            loader_install_module._KNOWN_LOCKED_LOADER_SHA256 = prior_locked_allowlist
        checks["known_locked_loader_upgrade"] = (
            locked_upgraded.state is LoaderInstallState.UPGRADED
            and loader_init.read_bytes() == current_loader_source
            and loader_manifest_path.read_bytes() == current_loader_manifest
            and stat.S_IMODE(loader_package.stat().st_mode) == 0o500
            and not any(path.name.startswith(".ads_bridge_loader-") for path in client_root.iterdir())
        )

        os.chmod(loader_package, 0o700)
        loader_init.write_bytes(locked_loader_source)
        loader_manifest_path.write_bytes(locked_manifest)
        os.chmod(loader_package, 0o500)
        loader_install_module._KNOWN_LOCKED_LOADER_SHA256 = frozenset(
            {hashlib.sha256(locked_loader_source).hexdigest()}
        )
        runner.fail_manifest_publish = True
        try:
            installer.install(initial_release_sha256=release_sha256)
        except LoaderInstallError:
            checks["known_locked_loader_upgrade_failure_restores"] = (
                loader_init.read_bytes() == locked_loader_source
                and loader_manifest_path.read_bytes() == locked_manifest
                and stat.S_IMODE(loader_package.stat().st_mode) == 0o500
                and not any(path.name.startswith(".ads_bridge_loader-") for path in client_root.iterdir())
            )
        finally:
            loader_install_module._KNOWN_LOCKED_LOADER_SHA256 = prior_locked_allowlist
        loader_install_module._KNOWN_LOCKED_LOADER_SHA256 = frozenset(
            {hashlib.sha256(locked_loader_source).hexdigest()}
        )
        try:
            installer.install(initial_release_sha256=release_sha256)
        finally:
            loader_install_module._KNOWN_LOCKED_LOADER_SHA256 = prior_locked_allowlist

        unknown = loader_package / "unknown.py"
        os.chmod(loader_package, 0o700)
        unknown.write_text("UNKNOWN = True\n", encoding="utf-8")
        os.chmod(unknown, 0o600)
        os.chmod(loader_package, 0o500)
        try:
            installer.check()
        except LoaderInstallError:
            checks["installer_unknown_rejected"] = True
        os.chmod(loader_package, 0o700)
        unknown.unlink()
        os.chmod(loader_package, 0o500)

        version_file = release_target / "ads_bridge" / "_version.py"
        os.chmod(version_file, 0o644)
        try:
            installer.check()
        except LoaderInstallError:
            checks["installer_release_tamper_rejected"] = True
        os.chmod(version_file, 0o600)

        activation_path = runtime_root / "activation.json"

        def migration_state() -> tuple[bytes, bytes, bytes, int, tuple[str, ...]]:
            temporary_entries = tuple(
                sorted(
                    str(path.relative_to(client_root))
                    for path in client_root.rglob("*")
                    if path.name.endswith((".replacement", ".backup", ".tmp"))
                )
            )
            return (
                loader_init.read_bytes(),
                loader_manifest_path.read_bytes(),
                activation_path.read_bytes(),
                stat.S_IMODE(loader_package.stat().st_mode),
                temporary_entries,
            )

        initial_activation_bytes = activation_path.read_bytes()
        os.chmod(loader_package, 0o700)
        loader_init.write_bytes(locked_loader_source)
        loader_manifest_path.write_bytes(locked_manifest)
        os.chmod(loader_package, 0o500)
        frozen_migration_state = migration_state()
        loader_install_module._KNOWN_LOCKED_LOADER_SHA256 = frozenset(
            {hashlib.sha256(locked_loader_source).hexdigest()}
        )
        try:
            try:
                installer.install(initial_release_sha256=migration_release_sha256)
            except LoaderInstallError:
                checks["loader_release_migration_requires_cas"] = migration_state() == frozen_migration_state
            try:
                installer.install(
                    initial_release_sha256=migration_release_sha256,
                    expected_current_release_sha256="f" * 64,
                )
            except LoaderInstallError:
                checks["loader_release_migration_stale_cas_rejected"] = migration_state() == frozen_migration_state

            migrated = installer.install(
                initial_release_sha256=migration_release_sha256,
                expected_current_release_sha256=release_sha256,
            )
        finally:
            loader_install_module._KNOWN_LOCKED_LOADER_SHA256 = prior_locked_allowlist
        migrated_activation = json.loads(activation_path.read_bytes())
        checks["loader_release_migration"] = (
            migrated.state is LoaderInstallState.UPGRADED
            and migrated_activation["generation"] == 2
            and migrated_activation["active_release_sha256"] == migration_release_sha256
            and migrated_activation["previous_release_sha256"] is None
            and migrated_activation["last_request_id"] is None
            and loader_init.read_bytes() == current_loader_source
            and loader_manifest_path.read_bytes() == current_loader_manifest
            and stat.S_IMODE(loader_package.stat().st_mode) == 0o500
            and migration_state()[-1] == ()
        )

        os.chmod(loader_package, 0o700)
        loader_init.write_bytes(locked_loader_source)
        loader_manifest_path.write_bytes(locked_manifest)
        os.chmod(loader_package, 0o500)
        activation_path.write_bytes(initial_activation_bytes)
        os.chmod(activation_path, 0o600)
        frozen_migration_state = migration_state()
        loader_install_module._KNOWN_LOCKED_LOADER_SHA256 = frozenset(
            {hashlib.sha256(locked_loader_source).hexdigest()}
        )
        runner.fail_activation_publish = True
        try:
            try:
                installer.install(
                    initial_release_sha256=migration_release_sha256,
                    expected_current_release_sha256=release_sha256,
                )
            except LoaderInstallError:
                checks["loader_release_migration_failure_restores"] = migration_state() == frozen_migration_state
            recovered_migration = installer.install(
                initial_release_sha256=migration_release_sha256,
                expected_current_release_sha256=release_sha256,
            )
        finally:
            loader_install_module._KNOWN_LOCKED_LOADER_SHA256 = prior_locked_allowlist
        checks["loader_release_migration_after_failure"] = (
            recovered_migration.state is LoaderInstallState.UPGRADED
            and json.loads(activation_path.read_bytes())["active_release_sha256"] == migration_release_sha256
            and migration_state()[-1] == ()
        )

        os.chmod(loader_package, 0o700)
        loader_init.write_bytes(locked_loader_source)
        loader_manifest_path.write_bytes(locked_manifest)
        os.chmod(loader_package, 0o500)
        activation_path.write_bytes(initial_activation_bytes)
        os.chmod(activation_path, 0o600)
        frozen_migration_state = migration_state()
        loader_install_module._KNOWN_LOCKED_LOADER_SHA256 = frozenset(
            {hashlib.sha256(locked_loader_source).hexdigest()}
        )
        runner.fail_activation_backup_remove = True
        try:
            try:
                installer.install(
                    initial_release_sha256=migration_release_sha256,
                    expected_current_release_sha256=release_sha256,
                )
            except LoaderInstallError:
                checks["loader_release_migration_backup_cleanup_failure_restores"] = (
                    migration_state() == frozen_migration_state
                )
            installer.install(
                initial_release_sha256=migration_release_sha256,
                expected_current_release_sha256=release_sha256,
            )
        finally:
            loader_install_module._KNOWN_LOCKED_LOADER_SHA256 = prior_locked_allowlist

        runner.ads_running = True
        before = activation_path.read_bytes()
        try:
            installer.uninstall()
        except LoaderInstallError:
            checks["running_ads_blocks_uninstall"] = activation_path.read_bytes() == before
        runner.ads_running = False
        removed = installer.uninstall()
        checks["exact_uninstall"] = (
            removed.state is LoaderInstallState.UNINSTALLED
            and not (client_root / "loader").exists()
            and not (client_root / "runtime").exists()
            and not (fake_home / "hpeesof" / "config" / "eesof_addons.xml").exists()
            and release_target.is_dir()
        )
        checks["uninstall_idempotent"] = installer.uninstall().state is LoaderInstallState.ALREADY_UNINSTALLED

        different_xml = fake_home / "hpeesof" / "config" / "eesof_addons.xml"
        different_xml.write_text("<EESof_Addons />\n", encoding="utf-8")
        os.chmod(different_xml, 0o600)
        before = different_xml.read_bytes()
        try:
            installer.install(initial_release_sha256=release_sha256)
        except LoaderInstallError:
            checks["existing_different_preserved"] = different_xml.read_bytes() == before

    return checks


def main() -> None:
    if len(sys.argv) != 5:
        raise SystemExit("usage: offline_loader_probe.py PACKAGE_SOURCE SHA256 PROFILE_SCOPE CLIENT_ID")
    package_source = Path(sys.argv[1])
    release_sha256, profile_scope, client_id = sys.argv[2:]
    if not package_source.is_absolute() or len(release_sha256) != 64:
        raise SystemExit("invalid probe arguments")

    checks: dict[str, bool] = {}
    with tempfile.TemporaryDirectory(prefix="ads-bridge-m4-loader-") as temporary:
        remote_root = Path(temporary) / "remote"
        client_root = remote_root / "profiles" / profile_scope / "clients" / client_id
        loader_root = client_root / "loader"
        loader_package = loader_root / "ads_bridge_loader"
        runtime_root = client_root / "runtime"
        release_target = client_root / "releases" / f"sha256-{release_sha256[:24]}"
        loader_package.mkdir(parents=True, mode=0o700)
        runtime_root.mkdir(mode=0o700)
        _materialize_release(
            package_source,
            release_target,
            release_sha256=release_sha256,
            profile_scope=profile_scope,
            client_id=client_id,
        )
        source_bytes = (release_target / "ads_bridge" / "loader_template.py").read_bytes()
        loader_init = loader_package / "__init__.py"
        loader_init.write_bytes(source_bytes)
        socket_scope = hashlib.sha256(
            b"ads-bridge-loader-socket\0" + profile_scope.encode() + b"\0" + client_id.encode()
        ).hexdigest()[:16]
        socket_path = remote_root / "sockets" / socket_scope / "endpoint.sock"
        config = {
            "schema": "ads-bridge-loader-config/1",
            "loader_version": "1",
            "profile_scope": profile_scope,
            "client_id": client_id,
            "socket_path": str(socket_path),
        }
        config_bytes = _canonical(config)
        (loader_package / "config.json").write_bytes(config_bytes)
        manifest = {
            "schema": "ads-bridge-loader-manifest/1",
            "loader_version": "1",
            "profile_scope": profile_scope,
            "client_id": client_id,
            "files": [
                _file_record("ads_bridge_loader/__init__.py", source_bytes),
                _file_record("ads_bridge_loader/config.json", config_bytes),
            ],
        }
        (loader_root / "manifest.json").write_bytes(_canonical(manifest))
        state = {
            "schema": "ads-bridge-activation-state/1",
            "loader_version": "1",
            "profile_scope": profile_scope,
            "client_id": client_id,
            "generation": 1,
            "active_release_sha256": release_sha256,
            "previous_release_sha256": None,
            "last_request_id": None,
        }
        state_path = runtime_root / "activation.json"
        state_path.write_bytes(_canonical(state))
        _private_tree(remote_root)
        os.chmod(loader_package, 0o500)

        loader = _load_module(loader_init)
        loaded_config, loaded_state_path = loader._load_config_and_verify_loader()
        loaded_state = loader._load_activation_state(loaded_state_path, loaded_config)
        loader._verify_release(client_root, loaded_config, release_sha256)
        checks["baseline"] = loaded_state == state
        checks["no_pycache"] = not any(
            path.name == "__pycache__" or path.suffix in {".pyc", ".pyo"} for path in remote_root.rglob("*")
        )

        version_file = release_target / "ads_bridge" / "_version.py"
        os.chmod(version_file, 0o644)
        try:
            loader._verify_release(client_root, loaded_config, release_sha256)
        except loader._LoaderError:
            checks["mode_tamper_rejected"] = True
        os.chmod(version_file, 0o600)

        unknown = release_target / "ads_bridge" / "unknown.py"
        unknown.write_text("UNKNOWN = True\n", encoding="utf-8")
        os.chmod(unknown, 0o600)
        try:
            loader._verify_release(client_root, loaded_config, release_sha256)
        except loader._LoaderError:
            checks["entry_tamper_rejected"] = True
        unknown.unlink()

        original = version_file.read_bytes()
        hardlink_peer = Path(temporary) / "hardlink-peer"
        version_file.unlink()
        hardlink_peer.write_bytes(original)
        os.chmod(hardlink_peer, 0o600)
        os.link(hardlink_peer, version_file)
        try:
            loader._verify_release(client_root, loaded_config, release_sha256)
        except loader._LoaderError:
            checks["hardlink_rejected"] = True
        version_file.unlink()
        version_file.write_bytes(original)
        os.chmod(version_file, 0o600)

        stale = dict(state)
        stale["active_release_sha256"] = "f" * 64
        replacement = dict(state)
        replacement.update(
            {
                "generation": 2,
                "active_release_sha256": release_sha256,
                "previous_release_sha256": release_sha256,
                "last_request_id": "11111111-2222-4333-8444-555555555555",
            }
        )
        before = state_path.read_bytes()
        try:
            loader._save_activation_state(
                state_path,
                config=loaded_config,
                expected=stale,
                replacement=replacement,
            )
        except loader._LoaderError:
            checks["stale_cas_rejected"] = state_path.read_bytes() == before
        loader._save_activation_state(
            state_path,
            config=loaded_config,
            expected=state,
            replacement=replacement,
        )
        checks["atomic_cas_saved"] = loader._load_activation_state(state_path, loaded_config) == replacement
        checks["state_private"] = stat.S_IMODE(state_path.stat().st_mode) == 0o600
        checks["no_temp_left"] = [path.name for path in runtime_root.iterdir()] == ["activation.json"]

    required = {
        "baseline",
        "no_pycache",
        "mode_tamper_rejected",
        "entry_tamper_rejected",
        "hardlink_rejected",
        "stale_cas_rejected",
        "atomic_cas_saved",
        "state_private",
        "no_temp_left",
    }
    result = {"ok": set(checks) == required and all(checks.values()), "checks": checks}
    installer_checks = _installer_checks(package_source, release_sha256, client_id)
    checks.update(installer_checks)
    required.update(
        {
            "installer_round_trip",
            "loader_package_read_only",
            "startup_file_is_python",
            "running_ads_blocks_disable",
            "disable_publish_failure_restores",
            "exact_disable_idempotent",
            "disabled_registration_repaired",
            "legacy_registration_check_rejected",
            "legacy_registration_repaired",
            "repair_publish_failure_restores",
            "vendor_directory_modes_preserved",
            "startup_state_reported",
            "invalid_startup_rejected",
            "known_loader_upgrade",
            "known_locked_loader_upgrade",
            "known_locked_loader_upgrade_failure_restores",
            "loader_upgrade_failure_restores",
            "unknown_loader_cache_digest_rejected",
            "unknown_loader_cache_name_rejected",
            "unknown_loader_cache_file_mode_rejected",
            "unknown_loader_cache_directory_mode_rejected",
            "installer_unknown_rejected",
            "installer_release_tamper_rejected",
            "loader_release_migration_requires_cas",
            "loader_release_migration_stale_cas_rejected",
            "loader_release_migration",
            "loader_release_migration_failure_restores",
            "loader_release_migration_after_failure",
            "loader_release_migration_backup_cleanup_failure_restores",
            "running_ads_blocks_uninstall",
            "exact_uninstall",
            "uninstall_idempotent",
            "existing_different_preserved",
        }
    )
    result = {"ok": set(checks) == required and all(checks.values()), "checks": checks}
    print("ADS_BRIDGE_M4_00_OFFLINE_LOADER_PROBE=" + json.dumps(result, separators=(",", ":"), sort_keys=True))
    if not result["ok"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
