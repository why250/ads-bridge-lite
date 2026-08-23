# M4B：ADS layout authoring 与 stream interchange

> **HISTORICAL / SUPERSEDED:** 这是 layout/stream typed 平台的旧提案，不是当前 roadmap。
> 当前 Bridge 不为这些高层工作流新增 operation；不要按本文恢复 backlog。

> 本文件只定义范围和验收，不维护 checkbox、认领或动态依赖。权威任务状态与依赖只看 [`PLAN.md`](../../PLAN.md)。

## 目标与边界

建立 ADS-native layout 数据模型、受控几何编辑和版图文件 interchange。参考项目的 layer/purpose、via、mosaic、routing 与
XStream 只用于工作流对照；schema、单位、坐标、technology 和 stream 语义必须由 ADS 2025 证据决定。

所有 live mutation/import 只在 disposable golden workspace。不得把视觉 selection、当前窗口或 layer palette 隐式状态当作目标；
不得自动修复 DRC/connectivity，也不得无证据声明 DRC clean。

## 任务规格

### M4B-01：capability investigation

调查 ADS layout/db、technology/layer/via/connectivity 与 GDSII/OASIS import/export 入口。记录 GUI-thread、license、PDK、
database/user unit、精度/rounding、layer mapping、hierarchy、transform、save/undo、stream log 和版本限制；逐项给 GO/受限/NO-GO。

### M4B-02：structured reader

实现有界 hierarchy、instance、shape/path/polygon、via、pin/terminal、label、layer/purpose、net、bbox、transform、database/user unit。
输出有稳定 ordering/pagination/cursor、canonical object identity 和 source design fingerprint；不依赖可见窗口、主题或 selection。

### M4B-03：typed geometry mutation

实现 ADS 支持的 create/move/transform/delete shape/path/polygon/via/label/instance 与明确 net/layer assignment。所有坐标、宽度、
角度、layer/via 名称先按 technology/unit 规则验证；target 绑定 expected fingerprint，stale design 在 mutation 前失败。

### M4B-04：preview/save/preflight

实现 layout batch preview、expected design fingerprint/CAS、transaction/save/re-read 和 connectivity/DRC preflight hook。
返回 before/after geometry 摘要、单位归一化、受影响 bbox/net/layer、save/partial 状态和恢复 snapshot。

### M4B-05：stream jobs

实现 ADS 实际支持格式的 import/export job。结构化请求包含 stream map、flatten/hierarchy、top identity、precision、overwrite、
cleanup policy 和 destination。结构化结果包含 launcher/return code、正式日志终态、warning/error、remote artifact snapshot、
size/SHA-256、download verification 和本地原子发布。timeout、日志变化、digest mismatch 或旧文件都不能误报成功。

### M4B-06：golden round-trip

建立小型层级 layout fixture，完成 inspect、geometry mutation、save/reopen、export→fresh import→inspect round-trip。
覆盖 malformed map、错误 PDK/layer/via、unit/precision、timeout、旧产物、下载中远端变化、失败保留和恢复。

## 阶段门判定

- G4B-01：schema 明确 unit、layer/purpose/net/hierarchy/transform；重复读取和分页稳定。
- G4B-02：只修改 fingerprint 绑定目标；非法 technology/layer/via/geometry 或 stale design 在 save 前失败。
- G4B-03：stream log、digest、top identity 和 round-trip 一致；失败不覆盖既有成功文件。
- G4B-04：ADS 不支持或证据不足的能力明确 unsupported/NO-GO，不使用 raw execution 补洞。
