# M4 typed SDK live 操作手册

> 本文只定义可重复操作，不维护任务状态。当前阶段与 checkbox 只看 [PLAN.md](../PLAN.md)；安全写语义见
> [M4 安全写规格](plan/m4-loader-and-safe-write.md)。

## 已授权边界

本次 live 写仅允许：

```text
workspace: /home/userone/Desktop/MyWorkspace_wrk
design:    MyLibrary_lib:BJT_IV_Gm_PowerCalcs:schematic
target:    SRC3.Vac
change:    1 mV → 2 mV → 1 mV
constraint: myworkspace.bjt_iv.src3.vac
```

agent 不创建、复制、替换或删除 workspace，不得修改其他 instance/parameter，也不启用 raw Python/AEL。

## 唯一手工 attach

1. 正常启动 ADS 2025。
2. 打开 `/home/userone/Desktop/MyWorkspace_wrk`。
3. 打开 `MyLibrary_lib:BJT_IV_Gm_PowerCalcs:schematic`。
4. 在 ADS Interactive Python Console 执行：

```python
exec(compile(open("/home/userone/.local/share/ads-bridge/spikes/m4-myworkspace-vac-9099035561e9e842/manual_attach_myworkspace_vac.py", encoding="utf-8").read(), "manual_attach_myworkspace_vac.py", "exec"))
```

5. 将 `ADS_BRIDGE_M4_MYWORKSPACE_ATTACH_RESULT=...` 完整一行返回给 agent。

固定 bootstrap 只加载 bundle
`c753e7654b9047c086c1a429315e96d05bf051c7779f6363dd68727427051d6d`，注册五个 read operation 与
`schematic.parameter.inspect/preview/set`；constraint 与 exact target 由 ADS 端持有，调用方不能替换。

## Agent 执行的 typed smoke

endpoint ready 后，agent 通过公共 `AdsSdk`：

1. inspect 并要求当前值严格归一化为 `0.001 V`；不匹配则在写前停止。
2. preview/apply `2 mV`，save 后 fresh inspect 必须为 `0.002 V`。
3. 重放旧 preview，必须作为 stale 拒绝且不得误报成功。
4. fresh preview/apply 恢复 `1 mV`，final inspect 必须为 `0.001 V`。
5. 撤销临时 forwarding 与 SSH ControlMaster。

若写请求已发出而后续检查异常，脚本只对同一 exact target fresh inspect，并在必要时 preview/apply 恢复 `1 mV`；不会
自动重放原写请求。出现 completion unknown 或 reconciliation lock 时停止并保留状态，不扩大恢复范围。

## 最终 restart 只读回读

typed smoke 后 fresh 启动 ADS，重新打开同一 workspace 与 schematic，再执行固定 read-only bootstrap：

```python
exec(compile(open("/home/userone/.local/share/ads-bridge/spikes/m4-readonly-f98bdba016061ca9/manual_attach_readonly_sdk.py", encoding="utf-8").read(), "manual_attach_readonly_sdk.py", "exec"))
```

agent 只调用 session/schematic read，要求 `SRC3.Vac` 语义值仍为 `1 mV`；不注册或调用 parameter write。完成后可直接退出 ADS。

## 结束 ADS

如果用户准备退出 ADS，可直接正常退出，Bridge 进程会结束；少数情况下 socket 文件节点可能残留。agent 必须先只读确认
ADS 进程不存在且没有 holder，才可只 unlink 精确的 ads-bridge runtime socket，不得扩大到目录或 workspace。

如果希望退出 ADS 前同步移除 socket，或 ADS 需要继续运行而 Bridge 应单独关闭，可在 Console 调用：

```python
from ads_bridge import stop_addon
stop_addon()
```

退出 ADS 时不额外修改或保存其他设计。restart 持久回读是否需要执行，以 [PLAN.md](../PLAN.md) 的当前任务为准。
