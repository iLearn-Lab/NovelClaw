# NovelClaw 2.1.0 发布说明

NovelClaw 2.1.0 在 2.0 的舰长协作系统上继续完善运行安全、部署探针和历史审计体验。

## 主要能力

- 舰长舰队支持 Scout、Builder、Architect 和 Expert 四个 Codex 档位。
- Fast 路由提供低延迟任务预算，复杂任务仍可使用 Deep 或 Expert。
- 计划、分派、执行和完成事件写入 JSONL 账本。
- Fleet 控制台支持计划历史、状态筛选、搜索、分页和详情时间线。
- `/api/v1/version` 返回产品版本、API 版本、能力清单和构建信息。
- `/api/v1/health` 保持健康探针兼容，同时返回运行契约元数据。
- `/readyz` 检查数据库可用性，响应会带有安全请求 ID。
- PowerShell 舰长入口支持预览、显式启动 Codex、等级预算和子进程回收。

## 兼容性

- Agent API 仍然使用 `/api/v1`，现有客户端无需修改版本路径。
- `/healthz` 仍只返回 `{"ok": true}`，适合容器和进程探针。
- 旧的写作任务会使用 Builder 默认路线，已有运行目录和数据库不需要迁移。

## 部署信息

可以在部署环境中设置下面的可选变量，用于支持包和版本诊断。

```text
NOVELCLAW_RELEASE_CHANNEL=stable
NOVELCLAW_BUILD_COMMIT=<git-sha>
```

## 验收

版本发布前应运行完整测试套件，并检查 `/api/v1/version`、`/console/fleet` 和 PowerShell Fast 计划流程。
