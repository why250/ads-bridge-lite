# M4 typed SDK live 操作手册

> 本文只定义可重复操作，不维护任务状态。当前阶段与 checkbox 只看 [PLAN.md](../PLAN.md)。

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
exec(compile(open("/home/userone/.local/share/ads-bridge/spikes/m4-myworkspace-vac-7cd39f3b5fdd9d40/manual_attach_myworkspace_vac.py", encoding="utf-8").read(), "manual_attach_myworkspace_vac.py", "exec"))
```

5. 将 `ADS_BRIDGE_M4_MYWORKSPACE_ATTACH_RESULT=...` 完整一行返回给 agent。

固定 bootstrap 只加载指定 bundle，注册固定 read operation、
`schematic.parameter.inspect/preview/set` 与 `simulation.run`；constraint、design 与结果点均由 ADS 端持有，调用方不能替换。

## Agent 执行的 typed smoke

endpoint ready 后，agent 通过公共 `AdsSdk`：

1. inspect，当前值必须严格归一化为 `0.001 V`；不匹配则在写前停止。
2. `set("2 mV")`，save 后 fresh inspect 必须为 `0.002 V`。
3. `set("1 mV")`，final inspect 必须为 `0.001 V`。
4. 撤销临时 forwarding 与 SSH ControlMaster。

`preview` 只用于查看当前值和拟议值，不是执行令牌。若写请求已发出而后续检查异常，脚本只对同一 exact target
fresh inspect，并在必要时 `set("1 mV")` 恢复；不会换 request ID 自动重试。出现 completion unknown 时停止并保留状态。

## M5 最小真实仿真 smoke

保持同一 workspace、schematic 和 bootstrap 运行，在本地仓库执行：

```powershell
python spikes/m4_05/run_myworkspace_simulation_live.py
```

脚本通过公共 `AdsSdk` 调用 `sdk.simulation.run()`，生成 fresh netlist、等待 ADS 同步完成，并读取新生成的结果。已验证证据：

```text
dataset: m5_minimal.ds
block:   Sweep1.DC1.DC
point:   IBB=20e-6 A, VCE=0 V
result:  IC.i=-6.263984142660266e-05 A
bundle:  79bba850b387a820fa9b06d57ff71498d02deadc7a4e60685e8b7a5221094224
```

这是一个固定 design、固定结果点的最小闭环，不是通用仿真或 dataset 抽象。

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
from ads_bridge.addon import stop_addon
stop_addon()
```

退出 ADS 时不额外修改或保存其他设计。restart 持久回读是否需要执行，以 [PLAN.md](../PLAN.md) 的当前任务为准。
