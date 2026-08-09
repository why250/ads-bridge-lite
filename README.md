# ads-bridge-lite

`ads-bridge-lite` 的目标是通过 Python、SSH 和结构化协议，安全地远程观察与控制
Keysight ADS，使后续自动化具备清晰的目标、结果、错误和审计边界。

当前项目仍处于研究和实现早期。M0 已证明：本地客户端能够经 SSH tunnel 调用现有 ADS 2025
GUI 会话中的只读能力，并由 ADS GUI 主线程返回结构化结果。M1 已将该方向收敛为 ADS GUI 内的
user-only `QLocalServer`、严格协议/结果、同机 client、有界 admission/replay 和 local status CLI。
M2 将继续实现远程 profile、SSH、部署与 Addon 生命周期自动化。

## 当前状态

| 项目 | 状态 |
| --- | --- |
| F0：ADS 2025 可行性调查 | 已完成 |
| M0：现有 ADS GUI 的只读 RPC 闭环 | 已完成，5/5 阶段门通过 |
| H0：M0 交接与新环境迁移准备 | 已完成 |
| M1：协议、结果模型与本地 Bridge | 已完成，3/3 阶段门通过 |
| M2：SSH tunnel、部署、profile 与生命周期 | READY；M2-01 等待新对话认领 |

跨对话的任务状态以 [PLAN.md](PLAN.md) 为唯一事实源。不要仅根据聊天记录判断任务是否完成。

## 建议阅读顺序

1. [实施计划与当前接力状态](PLAN.md)
2. [M0 到 M1 的任务交接](docs/m0-to-m1-handoff.zh-CN.md)
3. [新本地电脑与新 ADS 服务器迁移手册](docs/new-pc-and-server-migration.zh-CN.md)
4. [M0 验收结果与 dispatcher 决策](docs/m0-results-and-dispatcher-decision.zh-CN.md)
5. [M1-00 Qt event-loop IPC 验收结果](docs/m1-00-qt-ipc-results.zh-CN.md)
6. [M0 只读 RPC 协议与安全边界](docs/m0-protocol-and-safety.zh-CN.md)
7. [ADS 2025 远程控制桥可行性调查](docs/ads2025-remote-control-feasibility.zh-CN.md)

`spikes/m0/` 保存的是 M0 证据代码和人工验证脚本。除非正在复核 M0，不应把它当成 M1 的
正式包或长期部署目录。

## 本地快速验证

M0 代码只使用 Python 标准库；无需安装项目依赖。当前已验证 Python 3.11 和 3.13：

```powershell
git status --short
py -3.11 -W error -m unittest discover -s tests/m0 -v
py -3.13 -W error -m unittest discover -s tests/m0 -v
```

如果新电脑只有一个受支持的 Python，可先执行：

```powershell
python -W error -m unittest discover -s tests/m0 -v
```

M0 的参考结果是每个解释器 46/46 通过。换服务器后还必须完成迁移手册中的 ADS GUI、许可、
SSH、Qt 和只读能力检查；本地单元测试不能替代真实 ADS 验证。

## M1 正式包

正式 Python 包采用 `src/ads_bridge` 浅层布局，最低 Python 版本为 3.11。M1-02 提供版本化
`ads-bridge/1` request envelope、canonical UUID request ID、不可变操作注册表和严格 payload
schema；M1-03 提供统一 `ExecutionResult`、稳定错误分类及 health/capability 报告。M1-04 提供
ADS GUI 内的 user-only Qt Unix-socket endpoint、queued GUI dispatch 和显式生命周期；M1-05 提供
同机 Unix-socket client；M1-06 增加显式 payload/deadline 和 endpoint admission 上限；M1-07 增加有界
request-ID 去重与最终响应重放；M1-08 提供显式 local socket 状态 CLI。无需安装项目即可运行正式包单元测试：

```powershell
$env:PYTHONDONTWRITEBYTECODE = '1'
python -W error -m unittest discover -s tests/unit -v
Remove-Item Env:PYTHONDONTWRITEBYTECODE
```

`pyproject.toml` 已配置 setuptools、ruff 与 strict mypy；开发工具只在 `dev` extra 中声明，
协议实现没有运行时依赖，也不会在 import 时联网、写文件或启动线程/子进程。

`AdsClient.local()` 中的 “local” 指与 ADS GUI 位于同一 POSIX 主机；它不建立 SSH tunnel，也不从
Windows 电脑直接访问远端 Unix socket。当前阶段必须显式提供由用户私有目录保护的 socket 路径：

```python
from ads_bridge import AdsClient, new_request_id

client = AdsClient.local("/absolute/private/runtime/socket/endpoint.sock", timeout_seconds=20.0)
request_id = new_request_id()
result = client.call(
    "schematic.inspect_active",
    payload={"max_items_per_section": 25, "include_parameter_values": False},
    deadline_ms=3_000,
    request_id=request_id,
)
```

client 会在连接前验证 socket 父目录、节点类型、owner 和 mode，并在 Linux 上验证 peer UID；响应必须是
单帧、有界、严格 UTF-8 JSON，且 request ID 与 operation 必须精确匹配。client transport timeout 与请求
deadline 相互独立；已开始执行后超过 deadline 会返回 `completion_unknown`，不得据此自动重试。

Addon 固定最多接受 16 个并存连接和 8 个 pending 请求，GUI handler 并发恒为 1；超出 pending 上限的
请求返回保留原 request identity 的 `QUEUE_FULL`，第 17 个连接会被拒绝。SSH/profile 发现属于 M2。

Addon 对规范化请求保留最多 128 个 instance-local request identity。相同 request ID 和完全相同请求在执行中
返回 `REQUEST_IN_PROGRESS`，完成后重放缓存终态并设置 `meta.replayed=true`；相同 ID 对应不同请求时返回
`REQUEST_ID_CONFLICT`。transport timeout 后只能使用调用前保存的同一 ID 和完全相同请求查询，不得换 ID
自动重试；缓存项被有界淘汰后不再承诺识别旧 ID。

### Local status CLI

在与 ADS GUI 同一 POSIX 主机上，可直接检查 socket 安全属性、peer identity、严格 response 和固定 `health`
操作。源码运行方式如下；安装项目后可将 `python -m ads_bridge.cli` 换成 `ads-bridge`：

```bash
PYTHONPATH=src python -m ads_bridge.cli local status \
  --socket /absolute/private/runtime/socket/endpoint.sock \
  --timeout 5 \
  --json
```

输出使用固定 `ads-bridge-local-status/1` schema。退出码 0 表示 health success，1 表示 endpoint 不可达、
响应非法或 health operation failure，2 表示 CLI/configuration 错误。M1 local 命令不会建立 SSH，也不会从
Windows 直接访问远端 Unix socket；profile、自动远程执行、部署和 Addon 生命周期属于 M2。

## 安全边界

- ADS-local Qt endpoint 只能使用 owner-only Unix socket：父目录 0700、socket 0600；远程访问策略属于 M2。
- M0 TCP listener 仍只允许绑定 `127.0.0.1`，且每个实例使用新生成的高强度 bearer token；token 不得
  进入 Git、命令行参数、状态输出或日志。当前 M1 Unix socket 依赖 OS 权限和同 UID peer 校验。
- 不提供任意 Python/AEL 执行，不猜测 active design，不在用户设计上做破坏性测试。
- GUI/DE 调用必须串行进入真实 ADS GUI thread；dispatcher 不可用时 fail closed。
- client timeout 不等于 ADS 中的任务已经取消，不能自动重试可能产生副作用的请求。
- ADS 和许可证必须通过组织批准及厂商授权的安装、许可方式提供。

## 机器相关配置

当前仓库中的 `.codex/config.toml` 记录了 M0 开发电脑的 Help MCP 绝对路径，新电脑必须重新
配置。可从 [.codex/config.example.toml](.codex/config.example.toml) 开始，并参考
[迁移变量示例](config/migration-values.example.env)。示例只用于盘点和交接；M0 代码尚不会自动
读取这些变量，正式配置解析属于 M2。

任何本地配置、token、私钥、许可证文件和 `.env` 都不得提交。迁移前还应冻结并推送一个明确的
M0 Git 提交或标签，具体步骤见迁移手册。
