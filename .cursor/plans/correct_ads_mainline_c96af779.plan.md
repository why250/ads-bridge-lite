---
name: Correct ADS mainline
overview: 根因是 harness 而不是换模型。先把 AGENTS.md 写成项目宪法，打 tag 后做减法重构：保留已验证的单用户 ADS 读写闭环，删掉为并发/多用户臆造的 CAS 与抽象，不开始 M5。
todos:
  - id: tag-and-branch
    content: git tag pre-simplification-m4，再开 simplify-m4 分支；不改已验证 live 行为作为减法基线
    status: completed
  - id: constitution
    content: 把 AGENTS.md 写成项目宪法（目标、复杂度预算、两用例抽象门槛、停机规则）；PLAN.md 只保留当前 milestone
    status: completed
  - id: subtract-write-infra
    content: 保留 MyWorkspace 读改保存回读；删除 fingerprint/CAS/reconciliation/request-cache/write-boundary 等无真实场景的机制；preview 若保留则只展示值，不做授权令牌
    status: completed
  - id: slim-surface
    content: 公共包与 README 去掉 CAS/fingerprint 卖点；__init__.py 只导出用户类型；不把 M4A–M8/能力对照当任务
    status: completed
  - id: diet-tests-and-stop
    content: 只改与减法相关的测试；禁止为臆想故障补测；相关单测通过即停，不做 M5
    status: completed
isProject: false
---

# 把 ads-bridge-lite 拉回薄桥

## 最高原则

**ads-bridge-lite 是“让 Agent 使用 ADS 的薄桥接层”，不是“ADS 远程控制基础设施平台”。**

一段代码如果不能明显帮助 `read → modify → simulate → get result`，默认就不该存在。

## 根因（约 30% 模型，70% harness）

不是 Codex 凭空发明了哈希。README / M4 规格已经写死：preview、CAS、fingerprint、policy、completion_unknown、reconciliation。后续 agent 只是把这条链补全：

CAS → fingerprint → snapshot → stale detection → reconciliation → request cache → write boundary → 更多测试

当前真实环境是单用户、单 ADS session、串行 Agent，没有多人/并发/不可信客户端。这些机制在解决**目前不存在的问题**。

[AGENTS.md](AGENTS.md) 现在只有验证节奏，只挡住了过度 test，没挡住过度 architecture。PLAN.md 已经接近正确，但“不要做什么 / 何时停止”必须上移到 AGENTS.md，因为 Codex 开任务会先读它。

换模型改善有限，不解决根因。

```mermaid
flowchart TD
    AgentsMd[AGENTS.md_constitution]
    Product[Product_boundary]
    Budget[Complexity_budget]
    Plan[PLAN.md_one_milestone]
    Task[Codex_goal]
    Test[Targeted_tests]
    Smoke[Real_ADS_smoke]
    Stop[STOP]

    AgentsMd --> Product
    AgentsMd --> Budget
    Product --> Plan
    Budget --> Plan
    Plan --> Task
    Task --> Test
    Test --> Smoke
    Smoke --> Stop
```

## 真正该抄 virtuoso-bridge-lite 的什么

学核心形状，不学它现在的最终形态（649 commit、多服务器、layout、Maestro、skills）：

```text
Python / Agent → 简单稳定 API → Transport → 已运行的 ADS
```

ADS 骨架只保留：

```text
connect → inspect schematic → read/change parameter → save → generate netlist → simulate → read dataset
```

禁止把 distributed architecture、session 平台、security framework、recovery 语义、protocol 抽象、agent 基础设施当当前任务。

## 先冻 harness，再减法；先不要 M5

[PLAN.md](PLAN.md) 已写明 M4 剩余工作是删除实验代码和重复包装，且不再增加安全机制。下一步不是 M5。

开工顺序：

1. `git tag pre-simplification-m4`
2. `git switch -c simplify-m4`
3. 改 [AGENTS.md](AGENTS.md) 为项目宪法（见下节，按该草稿落地，可略压缩但不可删约束）
4. [PLAN.md](PLAN.md) 只保留当前交付：减法重构。顶部写明任务只看 PLAN.md；[docs/plan/original-plan-stage-explanation.zh-CN.md](docs/plan/original-plan-stage-explanation.zh-CN.md) 的 R0 路线和 [docs/plan/reference-parity.md](docs/plan/reference-parity.md) 的 M4A–M8 不是 backlog
5. 减法：保留已跑通能力 → 删除 supporting infrastructure → 看还能不能跑 → 能跑就说明删对了

目标是减少**概念数量**，不是追求行数。一次用户调用背后不应再要求理解 constraint / policy / fingerprint / snapshot / preview 令牌 / CAS / reconciliation / request id / completion state / write boundary。

## AGENTS.md 项目宪法（必须写入仓库）

按下列结构写进 [AGENTS.md](AGENTS.md)，保留现有 verification cadence：

- **Product goal**：单用户控制单个已运行 ADS GUI（本地或 SSH）。主 workflow 是 connect → inspect schematic → read/change parameter → save → run simulation → read result。为此优化，不为假想通用 remote execution platform 优化。
- **Simplicity first**：优先删代码；直接实现优于通用框架；先复用再新建模块；不为假想需求加基础设施；**两用例规则**：至少两个真实已有用例需要，才允许抽象。
- **未经当前可复现故障，禁止引入**：hashing/fingerprinting、CAS、request cache、persistent state、reconciliation、transaction 框架、generic policy engine、分布式调度、多用户、并发框架、新协议层、后台 daemon、HTTP 服务。机制只能解决当前 ADS workflow 里具体、可复现的问题。
- **Scope control**：先读 PLAN.md 当前交付，只读直接相关规格，不递归翻历史文档；不顺手改无关代码；不因旁边的“有用改进”扩任务。
- **Stop rule**：用户可见 workflow 可用、相关测试通过、无已观察到的回归 → **立即停止**。不继续重构、加固、泛化、写无关文档或补测。
- **Prompt 黑名单**（给后续 Codex 看）：不要用 robust / production ready / reliable / comprehensive / future proof / secure / generic / extensible 当任务目标。

## 公共 API：合并，不重写一套框架

已验证 live 行为必须保留：`MyWorkspace` 上 `SRC3.Vac: 1 mV → 2 mV → 1 mV`，save 后回读一致，失败不得报成功。

用户可见路径保持：

```text
connect → inspect schematic → read/change parameter → save → re-read
```

内部不要再让调用方携带 fingerprint 走 CAS。允许把 `inspect / preview / apply` **合并**成更薄的 `inspect` + `set`（`set` 内含写、save、回读），或让 `preview` 只显示 current/proposed/规范化文本、不再授权执行。这是删概念，不是新 SDK。

写入的充分实现：

```python
old = read_parameter()
write_parameter(new)
save()
actual = read_parameter()
if actual != new:
    return error
```

非法目标/值、save 失败、timeout/完成未知：仍不得报成功，也不得自动换 request ID 重试。这些是已观察到的失败语义，不是新安全平台。

[`src/ads_bridge/__init__.py`](src/ads_bridge/__init__.py) 目前导出 200+ 内部类型。公共包只留 `AdsSdk` 和少量 read/write 结果类型。

## Hash：先问防的是什么，再删

不是“看见 hash 就全仓库删除”。问：这个 hash 到底在防哪个**当前真实**错误？

- **删（当前无场景）**：参数 `fingerprint`、preview digest、CAS、`audit_trace_sha256`、reconciliation 按 `request_sha256` 占坑、为 stale preview 令牌服务的 snapshot 身份。它们防的是“用户 A 读完、用户 B 改了、用户 A 用旧状态覆盖”——现实里只有一个人和一个串行 Agent。
- **这次不动**：lifecycle 上传后核对文件内容；[src/ads_bridge/loader_install.py](src/ads_bridge/loader_install.py) 的 release CAS（已是 M8 可选，动它会再次偏航）。禁止再给 loader 加功能或 digest 测试。

优先删除/合并的模块（若删除后 MyWorkspace 闭环仍能表达）：[`change_preview.py`](src/ads_bridge/change_preview.py)、[`parameter_reconciliation.py`](src/ads_bridge/parameter_reconciliation.py)、[`write_boundary.py`](src/ads_bridge/write_boundary.py)、[`_request_cache.py`](src/ads_bridge/_request_cache.py) 上的幂等产品层、[`policy.py`](src/ads_bridge/policy.py) 若只服务 CAS。保留真正碰 ADS 的 [`ads2025_parameter_write.py`](src/ads_bridge/ads2025_parameter_write.py) 与单位/范围校验。

## 测试与停机

只改这次碰到的测试。删 digest 主断言：[tests/unit/test_change_preview.py](tests/unit/test_change_preview.py)、[tests/unit/test_parameter_reconciliation.py](tests/unit/test_parameter_reconciliation.py)。行为测试留下：非法值、save 失败不报成功、回读不一致。不为臆想故障模式加测试。

只跑改动相关单测与类型检查。需要时用现有 live smoke，不新造故障实验。通过即停。

## 以后每次 Codex 任务的说法

不要写“优化参数写入、提高可靠性”。写入 [prompt/prompt_20260820.md](prompt/prompt_20260820.md) 的短提示，以及可选 `/goal`：

```text
Simplify M4 of ads-bridge-lite without changing its currently
verified ADS behavior.

Outcome:
Public workflow remains connect → inspect → write/save → re-read,
with substantially fewer internal concepts.

Constraints:
- Do not add features, modules, abstractions, or safety mechanisms.
- Do not add hashing, fingerprinting, caching, or reconciliation.
- Do not handle concurrency, multi-user, or distributed cases.
- Preserve the verified MyWorkspace parameter workflow.
- Prefer deletion and merging over rewriting.

Verification:
Run only tests directly related to changed M4 behavior.
One existing live smoke if needed.

Stop:
Once existing M4 behavior works and relevant tests pass, stop immediately.
```

## 不做的边界

- 不开始 M5。
- 不删 SSH / manual attach / catalog / schematic 读。
- 不重写 loader 自动启动。
- 不追求测试数量靠近 virtuoso-bridge-lite。
- 不为“以后两个 agent 同时控 ADS”提前设计。
