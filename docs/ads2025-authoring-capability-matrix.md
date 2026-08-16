# ADS 2025 authoring capability matrix

> 适用版本：ADS 2025.0。本文是 M4A-01/M4B-01 的只读研究证据，不代表已注册生产 handler，也不解除
> [`PLAN.md`](../PLAN.md) 中的 M4/G4、M4A/G4A 或 disposable-workspace 阶段门。

证据优先级为 ADS2025 Help、`IC_Server:/opt/eda/agilent/ADS2025` 安装源码和官方示例。所有 mutation 结论仍须在
disposable workspace 中 live 验证；未找到 public typed API 的能力不使用 raw Python、通用 AEL 或 shell 补洞。

## M4A logical authoring

| 能力 | 判定 | ADS 2025 入口与边界 |
| --- | --- | --- |
| library/cell/view create/delete | GO（public） | `de.create_new_library`、`Library.create_cell/delete_cell`、`Cell.create_view/delete_view`；`_core/library.py:195-232,269-281,334-335`、`_core/cell.py:90-114` |
| design copy | GO（public） | `db_uu.copy_design()` 或 `Design.save_design_as()`；须有 destination collision/ownership 与独立 catalog 验证 |
| library/cell/view rename | NO-GO | 未发现 public rename/move L/C/V API；不能用私有实现或 shell 替代 |
| category/membership | NO-GO | Help 与 public package 均未找到稳定入口 |
| technology/PDK binding | 受限（public） | `Library.create_tech/delete_tech/create_layout_tech_from_*` 与 `attached_tech`；PDK、copy/attach 和 unit 语义需专用 fixture |
| schematic instance/net/term/pin/wire/label | GO（public） | `Design.add_instance/add_net/add_term/add_pin/add_wire/add_net_connection_label` 等；`db_uu/design.py:405-475,576-688,809-834` |
| ordinary scalar parameter | GO（public） | `instance.parameters[name].value = str`；compound/repeated 参数受限，server-owned constraint 决定 host serialization |
| interoperable CDF parameter | 受限（experimental） | `experimental.cdf.InstanceParams.set_param_value()` 后必须 `update_instance()`；不作为首个 ADS-native scalar 默认路径 |
| placement/orientation/delete | GO（public 子集） | `Ref.origin/orient`、`ApolloObject.delete_object()`；instance rename 未发现 public setter，暂 NO-GO |
| transaction/save | GO（public） | `de.db.Transaction(...).commit()/rollback()` 与 `Design.save_design()`；不宣称 atomic/durable fsync |
| save 后独立 reopen | 受限 | public `open_design(READ_ONLY)` 可重建 wrapper，但无 public design close；严格磁盘持久性需关闭 workspace/独立 ADS 进程回读 |
| manual symbol authoring | GO（public） | `db_uu.create_symbol()` 加 typed geometry/term/pin API |
| schematic→symbol generator | 受限（experimental） | `de.experimental.generate_symbol` 内含 AEL 调用，不属于当前生产 typed contract |
| ADS simulation netlist export | GO（public） | `Design.generate_netlist/create_netlist()`；只声明实际返回的 ADS simulation netlist |
| netlist import | NO-GO | 未找到 public typed import/parser；`nettransUtils` 实现/示例不作为生产 API |

## M4B layout and stream

| 能力 | 判定 | ADS 2025 入口与边界 |
| --- | --- | --- |
| hierarchy/instance/shape/layer/net/bbox reader | GO（public） | `Design.instances/nets/terms/shapes/bbox/get_layers`，shape 的 layer/purpose/outlines；必须 bounded、stable ordering、explicit LCV |
| typed geometry create/delete/edit | GO（public 子集） | `add_rectangle/circle/line/path/trace/polygon/instance/custom_via/pin/text` 与 `delete_object()`；无通用 transform setter 的类型采用 previewed replace，而不伪造原地编辑 |
| database/user units 与 precision | 受限 | `db_uu` float 会转换为 integer DBU；schema 必须公开 unit、DBU identity、rounding/rejection，不能承诺任意 float 精确 round-trip |
| layer/purpose/technology write | GO（高风险 public） | technology create/delete/save API 可用；PDK/reference technology、manufacturing grid 与 destructive recovery 必须 fixture 验证 |
| padstack/via/rules/nested technology | 受限（public） | `keysight.ads.de.tech.pads/rule/nested` 与官方 examples 可见；版本/PDK 破坏性高，需 live capability probe |
| connectivity construction/read | 受限 | typed nets/pins/inst-pins 与 transaction connectivity repair 可用；未证明通用 public connectivity checker |
| DRC execution | NO-GO | 未找到 public typed run-DRC API；不使用 AEL job 或 shell 补洞 |
| GDSII import/export | 受限 | 官方示例使用固定 `keysight.ads.ael.call.gds_*`。若未来实现，只能是 server-owned path/options/log 的固定 typed wrapper，不能接受 caller AEL；必须 digest/log/round-trip 验收 |
| OASIS import/export | NO-GO | Help、public Python/AEL 与安装 translator 均无足够证据 |
| legacy `arttrans` tools | NO-GO（生产） | 旧 executable 不能证明 ADS OA round-trip 支持，且不能用 raw shell 作为生产 capability |

## 跨域不变量

- 所有 ADS `de` 调用经 GUI dispatcher 串行执行；不以 current selection/window 作为 target。
- mutation、technology write 和 stream import 仅在 disposable workspace；每次有 exact LCV、preview/CAS、transaction/save、
  log/digest、partial/completion-unknown 与恢复证据。
- `Param.value` setter、transaction、save 均有 public 证据，但 ADS 没有 `Design.update()`；参数 update 阶段定义为
  constraint-specific typed callback/后置验证。
- raw Python、通用 AEL、任意 import path 和 shell 仍永久关闭。GDS 若继续研究，只评估固定 typed adapter；证据不足即 NO-GO。
