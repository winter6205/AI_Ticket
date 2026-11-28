# AI Ticket

AI Ticket 是一个单机部署的客服工单工作台。客户提交请求后会收到工单号。系统核查订单和支付记录，将工单分派给相应部门，并在遇到紧急工单时通知工作人员。工作人员可以查看处理依据、发布回复并更新工单状态。客户可以在同一个门户查询回复和进度。

演示使用只读沙箱数据，共有 12 笔订单，涵盖人民币（CNY）、美元（USD）和加元（CAD）。演示场景包括已发货、待发货、支付失败后重试成功，以及查询不存在的订单 `A9999`。订单 A1002 有两笔成功的 ¥299 扣款，会触发紧急售后通知。订单 A1001 只有一笔成功的 ¥199 扣款，客户报告重复扣款时，工单会标为中优先级，交由人工核查。

## 处理流程

1. **受理。** Next.js 接收客户请求。FastAPI 在调用模型前将受理回执写入 SQLite，确保重复提交的幂等性。
2. **分诊。** 兼容 OpenAI API 的模型在 LangGraph 工作流中运行。只读工具 `query_order` 和 `query_payment` 用于核查识别出的订单及其支付记录。后端验证模型结论后，再设置优先级并分派部门。
3. **通知。** 高优先级工单的通知状态从 `NONE` 进入 `SENDING`，随后变为 `SENT`、`FAILED` 或 `UNKNOWN`。确认送达（`SENT`）后即进入终态。确认被拒收（`FAILED`）时可以手动重试。送达结果不明确（`UNKNOWN`）时，工作人员须先检查接收端并明确确认，才能重试。服务启动时会将中断的发送标记为 `UNKNOWN`。
4. **处理。** 工作台展示分诊流程、工具查询依据、通知发送记录和审计历史。工作人员可以通过 SSE 实时查看重新分析的进度，审阅建议回复并发布给客户。

参见[架构决策记录](docs/architecture/AI_Ticket_System_ADRs_v1.1.md)和[工作台规格](docs/specs/interactive-triage-workbench.md)。

## 快速启动

安装 Docker 和 Compose v2，然后在仓库根目录创建本地环境配置文件。

```bash
cp .env.example .env
```

| 配置项 | 取值 |
| --- | --- |
| `MODEL_BASE_URL` | 使用 DeepSeek 时填写 `https://api.deepseek.com`，也可填写支持工具调用且兼容 OpenAI API 的服务地址 |
| `MODEL_API_KEY` | 在本地 `.env` 中填写服务商提供的密钥 |
| `MODEL_NAME` | `deepseek-flash`（DeepSeek V4.1 Flash，DS4.1F） |
| `FEISHU_WEBHOOK_URL` | 本地模拟器使用 `http://feishu-mock:9000/webhook` |
| `ANALYSIS_DEADLINE_SECONDS` | 可选的分析时限，默认 20 秒 |
| `NOTIFICATION_DEADLINE_SECONDS` | 可选的 Webhook 通知时限，默认 6.0 秒，最长 10 秒 |

```bash
docker compose up --build
```

调试和端到端验收使用 DeepSeek 官方 OpenAI 兼容 API。验收时配置 `MODEL_BASE_URL=https://api.deepseek.com` 和 `MODEL_NAME=deepseek-flash`。该 API 模型标识在验收期间对应的具体版本为 `DeepSeek-V4.1-Flash-1017`。参见[DeepSeek 官方模型说明](https://api-docs.deepseek.com/quick_start/pricing/)。

后端容器将 `host.docker.internal` 映射到宿主机网关，方便访问本地模型服务。如果在宿主机运行 Ollama，请使用 `http://host.docker.internal:11434/v1` 并选择支持工具调用的模型。宿主机 Ollama 的实际运行兼容性仍待验证。

| 入口 | 用途 |
| --- | --- |
| [客户门户](http://127.0.0.1:3000/) | 提交和查询工单 |
| [管理工作台](http://127.0.0.1:3000/admin) | 审阅、分派和处理工单 |
| [演示对比](http://127.0.0.1:3000/admin/compare) | 根据沙箱支付记录对比 A1002 和 A1001 |
| [后端调试](http://127.0.0.1:8000) | FastAPI 服务，交互式 API 文档位于 [`/docs`](http://127.0.0.1:8000/docs) |
| [飞书模拟器](http://127.0.0.1:9000) | 通过 `POST /webhook` 接收通知，通过 `GET /messages` 查看通知，通过 `POST /mode` 切换 `ok`、`fail` 或 `timeout` 模式 |

在客户门户打开 **查询工单进度**，输入回执中的工单号 `ticket_no` 和提交时填写的邮箱。邮箱不匹配时返回 HTTP 404。公开查询仅返回八个字段，分别为 `ticket_no`、`customer_name`、`description`、`order_id`、`status`、`public_reply`、`created_at` 和 `updated_at`。AI 分析结果和内部追踪记录可在管理工作台查看。

```bash
# 重启并保留现有 SQLite 数据
docker compose down && docker compose up

# 删除 ticket_data，以空工单库和重新初始化的沙箱数据启动
docker compose down -v && docker compose up --build
```

`ticket_data` 数据卷保存工单、分析和通知历史。重启飞书模拟器会清空内存中的 `/messages` 收件箱，并将模式重置为 `ok`。如果从 `registry-1.docker.io` 拉取基础镜像时超时，可在 Docker 守护进程的设置中配置可信的 Docker Hub 镜像源。

## 自动化验证

测试覆盖确认送达后禁止重发、发送失败后重试、送达结果未知时的确认及崩溃恢复、只读证据查询、退款结论及支付与物流事实一致性校验、公开查询字段白名单、幂等提交，以及浏览器断开连接后仍可保存分析结果的增量 SSE 流程。

请在对应目录运行各项命令。

| 目录 | 命令 | 已验证结果 |
| --- | --- | --- |
| `backend/` | `uv run --python 3.12 pytest -v` | 136 项测试通过 |
| `feishu-mock/` | `uv run --python 3.12 pytest -v` | 17 项测试通过 |
| `frontend/` | `pnpm test && pnpm typecheck && pnpm build` | 67 项测试通过，类型检查和独立构建通过 |
| 仓库根目录 | `python3 -m unittest discover -s scripts -v` | 27 项测试通过 |
| 仓库根目录 | `python3 scripts/check_release_bundle.py` | 8 项检查通过 |

## 工程总结

项目总投入约 **6 小时**。Codex 协助项目规划、起草 BRD、PRD、ADR 和规格文档，并协助录制演示。Claude 协助交付复核。

交付前的改进包括按分句校验退款结论、核对支付笔数与合计金额及物流状态是否与同次工具证据一致、校验未通过时把具体原因与工具证据回传模型修订一次、对模型诊断信息做脱敏、通过独立部署的 Next.js 代理转发增量 SSE，以及在浏览器断开后继续处理并保存结果。参见[工程问题记录](docs/logs/engineering-issues.md)和[项目状态](docs/status.md)。

待验证项包括在宿主机上实际运行 Ollama，以及可选企业试点对接真实 OIDC 和 SMTP 服务。

## 可选功能

- **可观测性。** 使用 `--profile observability` 启用 Phoenix 和 OpenTelemetry 追踪。参见[可观测性配置](docs/development.md#root-docker-compose)。
- **企业访问。** 结合基础 Compose 文件与 `docker-compose.enterprise.yml`，启用 OIDC、邮箱验证和严格的沙箱订单访问控制。参见[企业访问配置指南](docs/enterprise-access.md)。
