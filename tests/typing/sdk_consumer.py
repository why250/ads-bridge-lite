"""External-consumer typing contract for the installed ``ads_bridge.sdk``."""

from __future__ import annotations

from typing import assert_type

from ads_bridge.results import ExecutionResult
from ads_bridge.sdk import (
    AdsSdk,
    ChangePreview,
    ParameterApplyResult,
    ParameterCallResult,
    ParameterStateView,
)


def inspect_preview_set(
    sdk: AdsSdk,
) -> tuple[ParameterStateView | None, ChangePreview | None, ParameterApplyResult | None]:
    """Exercise the public generic result types without importing internals."""

    inspected = sdk.parameters.inspect("fixture.src1.vdc")
    assert_type(inspected, ParameterCallResult[ParameterStateView])
    state = inspected.value
    if state is None:
        return None, None, None

    previewed = sdk.parameters.preview("fixture.src1.vdc", "2 V")
    assert_type(previewed, ParameterCallResult[ChangePreview])
    preview = previewed.value
    if preview is None:
        return state, None, None

    written = sdk.parameters.set("fixture.src1.vdc", "2 V")
    assert_type(written, ParameterCallResult[ParameterApplyResult])
    return state, preview, written.value


def execute_ads_python(sdk: AdsSdk) -> ExecutionResult:
    """Exercise the core source-execution typing contract."""

    result = sdk.execute_python("bridge_result = {'ok': True}")
    assert_type(result, ExecutionResult)
    return result
