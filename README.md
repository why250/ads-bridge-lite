# ads-bridge-lite

`ads-bridge-lite` 的目标是通过 Python、SSH 和结构化协议，安全地远程观察与控制
Keysight ADS，使后续自动化具备清晰的目标、结果、错误和审计边界。

当前项目仍处于研究和实现早期。M0 已证明：本地客户端能够经 SSH tunnel 调用现有 ADS 2025
GUI 会话中的只读能力，并由 ADS GUI 主线程返回结构化结果。M0 是一次性验证，不是可部署的
生产服务；下一项技术工作是 M1-00 的 Qt event-loop IPC 验证。

## 当前状态

| 项目 | 状态 |
| --- | --- |
| F0：ADS 2025 可行性调查 | 已完成 |
| M0：现有 ADS GUI 的只读 RPC 闭环 | 已完成，5/5 阶段门通过 |
| H0：M0 交接与新环境迁移准备 | 进行中 |
| M1：协议、结果模型与本地 Bridge | 未开始 |

跨对话的任务状态以 [PLAN.md](PLAN.md) 为唯一事实源。不要仅根据聊天记录判断任务是否完成。

## 建议阅读顺序

1. [实施计划与当前接力状态](PLAN.md)
2. [M0 到 M1 的任务交接](docs/m0-to-m1-handoff.zh-CN.md)
3. [新本地电脑与新 ADS 服务器迁移手册](docs/new-pc-and-server-migration.zh-CN.md)
4. [M0 验收结果与 dispatcher 决策](docs/m0-results-and-dispatcher-decision.zh-CN.md)
5. [M0 只读 RPC 协议与安全边界](docs/m0-protocol-and-safety.zh-CN.md)
6. [ADS 2025 远程控制桥可行性调查](docs/ads2025-remote-control-feasibility.zh-CN.md)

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

## 安全边界

- ADS 内的 RPC listener 只允许绑定远端 `127.0.0.1`，远程访问统一经 SSH local forwarding。
- 每个 listener 实例都必须使用新生成的高强度 bearer token；token 不得进入 Git、命令行参数、
  状态输出或日志。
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
