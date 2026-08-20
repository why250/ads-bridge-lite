"""ADS 2025 ordinary-scalar adapter for one server-owned parameter target."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from typing import Any, Final, NoReturn, cast

from ads_bridge.catalog import CatalogLevel, CatalogReference
from ads_bridge.parameter_validation import (
    NormalizedParameterValue,
    ParameterTarget,
    ParameterValueKind,
)
from ads_bridge.parameter_write import (
    ParameterWriteCallFailed,
    ParameterWriteCompletionUnknown,
)
from ads_bridge.schematic import MAX_SCHEMATIC_SCAN_ITEMS, AdsSchematicReader, SchematicSnapshot

_TRANSACTION_COMMAND: Final = "Edit"
_MAX_HOST_VALUE_CODEPOINTS: Final = 4_224

DesignResolver = Callable[[CatalogReference], object]
ParameterUpdate = Callable[[object, object, str], None]


class Ads2025ParameterWriteConfigurationError(ValueError):
    """Server-owned ADS adapter configuration is unavailable or inconsistent."""


class _PostSetValueMismatch(RuntimeError):
    """The default post-set read did not return the assigned host string."""


class Ads2025OrdinaryParameterWriteAdapter:
    """Write one exact ADS ``db.Param`` through public transaction/save APIs.

    The independent re-read always invokes the injected resolver again and
    rebuilds a bounded ``AdsSchematicReader`` snapshot. It is an independent
    code path and wrapper resolution, not proof of cross-process disk
    durability; M4-07 must establish that proof by restarting ADS.
    """

    def __init__(
        self,
        target: ParameterTarget,
        de_module: object,
        db_uu_module: object,
        design_resolver: DesignResolver,
        *,
        boolean_tokens: Mapping[bool, str] | None = None,
        parameter_update: ParameterUpdate | None = None,
    ) -> None:
        """Bind exact public ADS types and a side-effect-free design resolver."""

        if not isinstance(target, ParameterTarget):
            raise TypeError("ADS parameter adapter target must be a ParameterTarget")
        if not callable(design_resolver):
            raise TypeError("ADS parameter adapter design_resolver must be callable")
        try:
            db_module = _attribute(de_module, "db")
            transaction_type = _attribute(db_module, "Transaction")
            parameter_type = _attribute(db_module, "Param")
            design_type = _attribute(db_uu_module, "Design")
        except BaseException:
            raise Ads2025ParameterWriteConfigurationError(
                "ADS 2025 typed parameter-write dependencies are unavailable"
            ) from None
        if not callable(transaction_type) or not isinstance(parameter_type, type) or not isinstance(design_type, type):
            raise Ads2025ParameterWriteConfigurationError("ADS 2025 typed parameter-write dependencies are invalid")
        tokens = _validate_boolean_tokens(boolean_tokens)
        if parameter_update is not None and not callable(parameter_update):
            raise TypeError("ADS parameter adapter parameter_update must be callable")

        self._target = target
        self._resolver = design_resolver
        self._transaction_type: Callable[..., object] = transaction_type
        self._parameter_type = parameter_type
        self._design_type = design_type
        self._boolean_tokens = tokens
        self._parameter_update = parameter_update
        self._reader = AdsSchematicReader()
        self._fresh_design: object | None = None
        self._active_design: object | None = None
        self._active_transaction: object | None = None
        self._active_parameter: object | None = None
        self._rendered_value: str | None = None
        self._commit_returned = False
        self._save_returned = False
        self._read_back_expected = False

    def read_fresh_snapshot(self, target: ParameterTarget) -> SchematicSnapshot:
        """Resolve and read the exact design immediately before validation."""

        self._require_target(target)
        if self._has_active_write or self._read_back_expected:
            self._call_failed("ADAPTER_STATE_INVALID")
        self._fresh_design = None
        design = self._resolve_design(target.view, phase="fresh_resolve")
        snapshot = self._read_snapshot(target.view, design, phase="fresh_read")
        self._fresh_design = design
        return snapshot

    def open_transaction(self, view: CatalogReference) -> None:
        """Open one public ADS transaction for the freshly read exact design."""

        self._require_view(view)
        design = self._fresh_design
        if design is None or self._has_active_write or self._save_returned:
            self._call_failed("ADAPTER_STATE_INVALID")
        self._fresh_design = None
        try:
            transaction = self._transaction_type(design, command=_TRANSACTION_COMMAND)
        except BaseException as exc:
            self._completion_unknown("ADS_TRANSACTION_OPEN_UNKNOWN", exc)
        if transaction is None:
            self._completion_unknown("ADS_TRANSACTION_OPEN_UNKNOWN", None)
        self._active_design = design
        self._active_transaction = transaction
        self._commit_returned = False

    def mutate_parameter(
        self,
        target: ParameterTarget,
        proposed: NormalizedParameterValue,
    ) -> None:
        """Assign one rendered scalar to the only exact ordinary ADS parameter."""

        self._require_target(target)
        if not isinstance(proposed, NormalizedParameterValue):
            raise TypeError("ADS parameter mutation requires a NormalizedParameterValue")
        design = self._require_open_transaction("mutation_state")
        parameter = self._locate_parameter(design)
        rendered = self._render_host_value(proposed)
        try:
            cast(Any, parameter).value = rendered
        except BaseException as exc:
            self._completion_unknown("ADS_PARAMETER_MUTATION_UNKNOWN", exc)
        self._active_parameter = parameter
        self._rendered_value = rendered

    def apply_parameter_update(self, view: CatalogReference) -> None:
        """Run one injected typed callback or the default exact post-set read."""

        self._require_view(view)
        design = self._require_open_transaction("parameter_update_state")
        parameter = self._active_parameter
        rendered = self._rendered_value
        if parameter is None or rendered is None:
            self._call_failed("ADAPTER_STATE_INVALID")
        if parameter is None or rendered is None:  # pragma: no cover - _call_failed does not return
            raise RuntimeError("unreachable adapter state")
        if self._parameter_update is None:
            try:
                if _attribute(parameter, "value") != rendered:
                    raise _PostSetValueMismatch
            except _PostSetValueMismatch:
                self._call_failed("ADS_PARAMETER_UPDATE_FAILED")
            except BaseException:
                self._call_failed("ADS_PARAMETER_UPDATE_FAILED")
        else:
            try:
                self._parameter_update(design, parameter, rendered)
            except ParameterWriteCallFailed:
                raise
            except ParameterWriteCompletionUnknown:
                raise
            except BaseException as exc:
                self._completion_unknown("ADS_PARAMETER_UPDATE_UNKNOWN", exc)

    def commit_transaction(self, view: CatalogReference) -> None:
        """Commit the exact active transaction without claiming persistence."""

        self._require_view(view)
        transaction = self._active_transaction
        self._require_open_transaction("transaction_commit_state")
        commit = _callable_attribute(transaction, "commit", phase="transaction_commit_lookup")
        try:
            commit()
        except BaseException as exc:
            self._completion_unknown("ADS_TRANSACTION_COMMIT_UNKNOWN", exc)
        self._active_transaction = None
        self._active_parameter = None
        self._rendered_value = None
        self._commit_returned = True

    def rollback_transaction(self, view: CatalogReference) -> None:
        """Rollback the exact active transaction and discard all adapter handles."""

        self._require_view(view)
        transaction = self._active_transaction
        self._require_open_transaction("transaction_rollback_state")
        rollback = _callable_attribute(transaction, "rollback", phase="transaction_rollback_lookup")
        try:
            rollback()
        except BaseException as exc:
            self._completion_unknown("ADS_TRANSACTION_ROLLBACK_UNKNOWN", exc)
        self._clear_write_state()
        self._read_back_expected = True

    def save_design(self, view: CatalogReference) -> None:
        """Call public ``save_design`` after commit."""

        self._require_view(view)
        design = self._active_design
        if design is None or self._active_transaction is not None or not self._commit_returned or self._save_returned:
            self._call_failed("ADAPTER_STATE_INVALID")
        save_design = _callable_attribute(design, "save_design", phase="save_lookup")
        try:
            save_design()
        except BaseException as exc:
            self._completion_unknown("ADS_SAVE_UNKNOWN", exc)
        self._active_design = None
        self._commit_returned = False
        self._save_returned = True
        self._read_back_expected = True

    def read_back_independently(self, target: ParameterTarget) -> SchematicSnapshot:
        """Resolve a wrapper again and rebuild the bounded schematic snapshot."""

        self._require_target(target)
        if self._has_active_write or not self._read_back_expected or self._fresh_design is not None:
            self._call_failed("ADAPTER_STATE_INVALID")
        design = self._resolve_design(target.view, phase="independent_resolve")
        snapshot = self._read_snapshot(target.view, design, phase="independent_read")
        self._save_returned = False
        self._read_back_expected = False
        return snapshot

    @property
    def _has_active_write(self) -> bool:
        return self._active_design is not None or self._active_transaction is not None

    def _require_target(self, target: ParameterTarget) -> None:
        if not isinstance(target, ParameterTarget):
            raise TypeError("ADS parameter adapter target must be a ParameterTarget")
        if target != self._target:
            self._call_failed("ADS_TARGET_MISMATCH", "target_mismatch")

    def _require_view(self, view: CatalogReference) -> None:
        if not isinstance(view, CatalogReference) or view.level is not CatalogLevel.VIEW:
            raise TypeError("ADS parameter adapter view must be an exact CatalogReference")
        if view != self._target.view:
            self._call_failed("ADS_TARGET_MISMATCH", "view_mismatch")

    def _resolve_design(self, view: CatalogReference, *, phase: str) -> object:
        try:
            design = self._resolver(view)
        except BaseException as exc:
            self._call_failed("ADS_DESIGN_RESOLUTION_FAILED", phase, exc)
        if not isinstance(design, self._design_type):
            self._call_failed("ADS_DESIGN_RESOLUTION_FAILED", f"{phase}_type")
        return design

    def _read_snapshot(self, view: CatalogReference, design: object, *, phase: str) -> SchematicSnapshot:
        try:
            return self._reader.read(view, design, include_parameter_values=True)
        except BaseException as exc:
            self._call_failed("ADS_SNAPSHOT_READ_FAILED", phase, exc)

    def _require_open_transaction(self, phase: str) -> object:
        design = self._active_design
        if design is None or self._active_transaction is None or self._commit_returned or self._save_returned:
            self._call_failed("ADAPTER_STATE_INVALID", phase)
        return design

    def _locate_parameter(self, design: object) -> object:
        try:
            instances = _bounded_iterable(_attribute(design, "instances"))
            matching_instances = [
                instance
                for instance in instances
                if _bounded_name(_attribute(instance, "inst_name")) == self._target.instance
            ]
        except BaseException as exc:
            self._call_failed("ADS_PARAMETER_LOOKUP_FAILED", "instance_lookup", exc)
        if len(matching_instances) != 1:
            self._call_failed("ADS_PARAMETER_LOOKUP_FAILED", "instance_cardinality")
        instance = matching_instances[0]
        try:
            master = _attribute(instance, "master_lcv_name")
            master_identity = (
                _bounded_name(_attribute(master, "library_name")),
                _bounded_name(_attribute(master, "cell_name")),
                _bounded_name(_attribute(master, "view_name")),
            )
        except BaseException as exc:
            self._call_failed("ADS_PARAMETER_LOOKUP_FAILED", "master_identity", exc)
        definition = self._target.instance_definition
        if master_identity != (definition.library, definition.cell, definition.view):
            self._call_failed("ADS_PARAMETER_LOOKUP_FAILED", "master_mismatch")
        try:
            parameters = _bounded_indexed(_attribute(instance, "parameters"))
            matching_parameters = [
                parameter
                for parameter in parameters
                if _bounded_name(_attribute(parameter, "name")) == self._target.parameter
            ]
        except BaseException as exc:
            self._call_failed("ADS_PARAMETER_LOOKUP_FAILED", "parameter_lookup", exc)
        if len(matching_parameters) != 1:
            self._call_failed("ADS_PARAMETER_LOOKUP_FAILED", "parameter_cardinality")
        parameter = matching_parameters[0]
        if not isinstance(parameter, self._parameter_type):
            self._call_failed("ADS_PARAMETER_LOOKUP_FAILED", "parameter_type")
        return parameter

    def _render_host_value(self, value: NormalizedParameterValue) -> str:
        if value.kind is ParameterValueKind.BOOLEAN:
            tokens = self._boolean_tokens
            if tokens is None or type(value.value) is not bool:
                self._call_failed("ADS_HOST_SERIALIZATION_FAILED", "boolean_token")
            if tokens is None or type(value.value) is not bool:  # pragma: no cover - _call_failed does not return
                raise RuntimeError("unreachable boolean serialization state")
            rendered = tokens[value.value]
        elif value.kind is ParameterValueKind.INTEGER:
            if type(value.value) is not int:
                self._call_failed("ADS_HOST_SERIALIZATION_FAILED", "integer_value")
            rendered = str(value.value)
        elif value.kind is ParameterValueKind.DECIMAL:
            if not isinstance(value.value, str):
                self._call_failed("ADS_HOST_SERIALIZATION_FAILED", "decimal_value")
            rendered = value.value if value.unit is None else f"{value.value} {value.unit}"
        elif value.kind in {ParameterValueKind.ENUM, ParameterValueKind.TEXT}:
            if not isinstance(value.value, str):
                self._call_failed("ADS_HOST_SERIALIZATION_FAILED", "string_value")
            rendered = value.value
        else:  # pragma: no cover - normalized model owns the enum
            self._call_failed("ADS_HOST_SERIALIZATION_FAILED", "value_kind")
        if not 0 <= len(rendered) <= _MAX_HOST_VALUE_CODEPOINTS or any(
            ord(character) < 32 or ord(character) == 127 for character in rendered
        ):
            self._call_failed("ADS_HOST_SERIALIZATION_FAILED", "rendered_value")
        return rendered

    def _clear_write_state(self) -> None:
        self._active_design = None
        self._active_transaction = None
        self._active_parameter = None
        self._rendered_value = None
        self._commit_returned = False
        self._save_returned = False
        self._read_back_expected = False

    @staticmethod
    def _call_failed(code: str, *_unused: object) -> NoReturn:
        raise ParameterWriteCallFailed(code)

    @staticmethod
    def _completion_unknown(code: str, *_unused: object) -> NoReturn:
        raise ParameterWriteCompletionUnknown(code)


def _validate_boolean_tokens(value: Mapping[bool, str] | None) -> dict[bool, str] | None:
    if value is None:
        return None
    tokens = dict(value)
    if set(tokens) != {False, True} or any(type(key) is not bool for key in tokens):
        raise Ads2025ParameterWriteConfigurationError("boolean tokens must define exact false and true values")
    for token in tokens.values():
        if (
            not isinstance(token, str)
            or not 1 <= len(token) <= _MAX_HOST_VALUE_CODEPOINTS
            or any(ord(character) < 32 or ord(character) == 127 for character in token)
        ):
            raise Ads2025ParameterWriteConfigurationError("boolean tokens must be bounded host strings")
    if tokens[False] == tokens[True]:
        raise Ads2025ParameterWriteConfigurationError("boolean tokens must be distinct")
    return tokens


def _attribute(value: object, name: str) -> object:
    return getattr(value, name)


def _callable_attribute(value: object, name: str, *, phase: str) -> Callable[[], object]:
    try:
        candidate = _attribute(value, name)
    except BaseException:
        raise ParameterWriteCallFailed("ADS_API_UNAVAILABLE") from None
    if not callable(candidate):
        raise ParameterWriteCallFailed("ADS_API_UNAVAILABLE")
    return cast(Callable[[], object], candidate)


def _bounded_name(value: object) -> str:
    if (
        not isinstance(value, str)
        or not 1 <= len(value) <= 512
        or any(ord(character) < 32 or ord(character) == 127 for character in value)
    ):
        raise ValueError("ADS name is invalid")
    return value


def _bounded_iterable(value: object) -> tuple[object, ...]:
    items: list[object] = []
    for item in iter(cast(Iterable[object], value)):
        if len(items) >= MAX_SCHEMATIC_SCAN_ITEMS:
            raise ValueError("ADS collection exceeds the bound")
        items.append(item)
    return tuple(items)


def _bounded_indexed(value: object) -> tuple[object, ...]:
    collection = cast(Sequence[object], value)
    count = len(collection)
    if count > MAX_SCHEMATIC_SCAN_ITEMS:
        raise ValueError("ADS collection exceeds the bound")
    return tuple(collection[index] for index in range(count))


__all__ = [
    "Ads2025OrdinaryParameterWriteAdapter",
    "Ads2025ParameterWriteConfigurationError",
    "DesignResolver",
    "ParameterUpdate",
]
