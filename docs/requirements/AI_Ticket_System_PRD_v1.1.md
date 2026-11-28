DOCUMENT ID: PRD-AITKT-2026-001  \|  INTERNAL STANDARD

# AI Ticket 智能工单管理与自动化系统

## 企业内部开发标准产品需求规格说明书（PRD）

| 文档编号 | PRD-AITKT-2026-001 | 当前版本 | V1.1 |
| --- | --- | --- | --- |
| 文档状态 | 研发基线锁定 | 密级分类 | 内部公开（受控） |
| 适用系统 | AI Ticket 智能工单管理与自动化系统 | 归属部门 | 平台产品与研发工程部 |
| 生效日期 | 2026-11-26 | 适用阶段 | 立项、详细设计、研发与测试验收 |

## 文档修订记录

| 版本号 | 修订日期 | 修订说明 | 编制/评审角色 |
| --- | --- | --- | --- |
| V1.1 | 2026-11-26 | 初版基线发布，确立 V1.1 范围、业务规则、技术契约与架构决策。 | 产品经理 / 应用架构师 |

## 1. 文档概述与核心术语表

本规格说明书用于指导 AI Ticket 智能工单管理与自动化系统 V1.1 的前后端研发、AI 编排实现、数据库建表、容器化部署及自动化测试交付。所有业务规则、字段契约、状态流转及异常分支以本文档为唯一开发依据。

| 术语 | 英文标识 | 精确业务与系统定义 |
| --- | --- | --- |
| 工单 | Ticket | 客户提交的单一服务请求实体，拥有系统生成的全局唯一工单编号（如 TKT-20261126-0001），持久化生命周期独立于 AI 分析成败。 |
| 公开回复 | Public Reply | 由管理员撰写并面向客户可见的处理答复，仅随客户查询接口返回；与仅限管理端查看的 AI 处理建议严格物理隔离。 |
| 分析执行记录 | Analysis Run | 单次调用大语言模型执行工单研判的完整版本化记录，含触发方式、模型标识、分类/优先级/摘要/建议结果、状态、耗时及 Token 消耗。 |
| 工具调用记录 | Tool Call Log | 在某次 Analysis Run 期间，由模型自主发起的只读工具调用明细，持久记录工具名称、入参 JSON 与返回结果 JSON。 |
| 紧急通知 | Urgent Notification | 仅对高优先级工单向配置 Webhook 地址发送的飞书文本格式告警，执行“成功永久锁定、失败允许重试、超时记为结果未知且禁自动重发”状态机。 |
| 飞书仿真网关 | Feishu Mock Gateway | 独立运行并暴露宿主机 9000 端口的 Webhook 仿真容器，用于模拟正常送达、HTTP 500 失败及 30 秒延迟响应三种下游状态。 |

## 2. 系统架构与多端入口规划

系统采用单机三容器微服务化边界编排：Web 前端容器（Next.js）同时承载用户端与管理端路由，并通过内置服务端路径重写代理后端接口；核心业务后端容器（FastAPI + LangGraph + SQLite）负责全部持久化、AI 工具编排与通知状态机；独立飞书仿真网关容器（FastAPI）暴露 9000 端口供联调与验收验证。此外提供可选的本地可观测性 Compose Profile，用于按需启动单容器遥测看板。

| 服务模块 | 技术栈 | 对外端口 / 路由 | 核心职责边界 |
| --- | --- | --- | --- |
| Web 应用端 (web) | Next.js (TypeScript) | 宿主机 :3000<br>/（用户端）<br>/admin（管理端） | 渲染客户提交与查询页面、管理端列表与详情处置页面；通过 Next.js rewrites 将 /api/* 代理至内网 http://backend:8000，消除浏览器跨域配置。 |
| 业务与 AI 后端 (backend) | Python FastAPI + LangChain/LangGraph + SQLite | 宿主机 :8000（调试）<br>内网 :8000 | 承载核心领域引擎 TicketEngine、SQLite WAL 持久化、OpenAI 兼容模型与只读工具编排、部门路由及告警幂等状态机。 |
| Feishu Mock Gateway (loopback 9000) | Python FastAPI | 宿主机 :9000 | 独立模拟飞书群机器人 Webhook，实现消息接收保存、历史查询与 ok/fail/timeout 模式动态切换。 |
| 本地可观测看板 (phoenix，可选) | Arize Phoenix (Profile) | 宿主机 :6006（仅按需启动） | 通过 --profile observability 启动，接收后端 OTel 旁路遥测数据，提供本地可视化 Trace 与成本监控，默认编排不启动。 |

## 3. 详细功能需求规格

### 3.1 用户端模块（路由：/）

用户端免登录直达，页面布局划分为“提交新工单”与“查询工单进度”两个核心功能区（支持标签切换或上下分栏）。

#### 3.1.1 工单提交功能

| 字段名称 | 字段标识 | 类型与长度 | 必填 | 校验与处理规则 |
| --- | --- | --- | --- | --- |
| 客户姓名 | customer_name | String (1-64) | 是 | 去除首尾空白后非空。 |
| 联系邮箱 | customer_email | String (5-128) | 是 | 标准邮箱格式校验；入库及查询比对前统一执行 trim 与转小写归一化。 |
| 订单号 | order_id | String (0-32) | 否 | 可选单独填写；为空时系统须自动识别问题描述正文中嵌写的订单号（如“订单 A1002…”）。统一去空格转大写归一化。 |
| 问题描述 | description | Text (5-2000) | 是 | 去除首尾空白后不少于 5 个字符，支持多行文本输入。 |

- Display conflicting candidate order IDs before submission. Send confirmed_order_id with the selected candidate. The server validates it against the normalized candidates and stores effective_order_id and its source. Unconfirmed or ambiguous IDs result in medium priority and a request for clarification. The detail view distinguishes the submitted, resolved and queried IDs.

- Disable the submit button while a request is active. Send a client-generated submission_id and retain it after ambiguous transport failure. Atomically store it with a canonical request fingerprint. The same key and input return the original receipt without rerunning analysis or delivery. A different input with the same key returns 409. Each deliberate new submission uses a fresh key, including identical content.

- 提交成功反馈：接口返回 HTTP 201，页面清晰展示系统生成的唯一工单编号（支持一键复制）、提交邮箱与当前处理状态，并提示用户凭“工单编号 + 邮箱”随时查询后续进度。即使后端 AI 分析失败，建单本身仍返回成功并给出工单编号，不得向客户抛出内部模型报错细节。

#### 3.1.2 工单进度查询功能

- 双因子精确匹配：客户必须同时输入“工单编号”与“提交时邮箱”。后端对邮箱执行 trim + 小写归一化后与数据库记录精确比对。

- 未匹配处理：若工单编号不存在或编号存在但邮箱不匹配，后端统一返回 HTTP 404 及模糊提示“未找到匹配的工单，请核对工单编号与邮箱”，避免暴露单号存在性。

- 服务端响应字段强制隔离：查询接口仅返回工单编号、客户姓名、原始问题描述、填写的订单号、当前处理状态、管理员公开回复、创建时间及更新时间。AI 分类、优先级、摘要、处理建议、部门与负责人内部信息、工具调用明细及通知记录必须在服务端 DTO 序列化阶段彻底剔除，严禁下发至浏览器。

### 3.2 管理端模块（路由：/admin 及 /admin/tickets/[ticket_no]）

管理端免登录直达，面向内部运营与管理员提供全景工单处置能力。

#### 3.2.1 列表总览与轻量聚合 KPI

- 顶部聚合指标卡（数据源自 SQLite 实时聚合）：展示四项运营核心指标：工单总数、待处理工单数、高优先级工单数、累计分析 Token 用量及估算调用成本（元/美元，按配置模型单价计算）。

- 列表展示字段与筛选：支持按状态（全部/待处理/处理中/已解决）、优先级（高/中/低）、所属部门、分析状态及关键词筛选；列表行展示工单编号、客户姓名/邮箱、问题摘要（分析失败时回退展示原始问题前 50 字）、AI 分类、优先级徽标、所属部门与负责人、处理状态、最新通知状态及创建时间。列表默认按创建时间倒序排列。

#### 3.2.2 工单详情审阅与操作规格

| 操作/视图项 | 功能规格与交互约束 | 后端持久化与联动规则 |
| --- | --- | --- |
| 全景只读信息区 | 展示原始客户信息与问题描述、提取到的订单号、当前生效的 AI 分类/优先级/摘要/处理建议、历史分析记录折叠时间线（含单次模型名、状态、失败报错、耗时与 Token）、每次分析关联的工具调用记录（工具名、入参 JSON、出参 JSON）及告警发送流水。 | 全部读取自 SQLite 持久化表，页面刷新及容器重启后完整保留。 |
| 状态流转修改 | 提供状态选择器，支持在“待处理 -&gt; 处理中 -&gt; 已解决”之间推进（同时允许管理员按需回退修正）。 | 更新 tickets.status 与 updated_at，并向 ticket_events 追加 STATUS_CHANGED 事件。 |
| 部门与负责人改派 | 部门下拉框（技术组/售后组/客服组）与负责人输入框/选择器支持独立自由修正（解耦管理模式）。 | 更新 tickets.department_id 与 assignee_name；保留 tickets.ai_category 原值不篡改；追加 ASSIGNEE_CHANGED 事件；不自动重发飞书告警。 |
| 公开回复编辑与发布 | 提供公开回复文本框与保存/发布按钮，支持多次修订更新。 | 写入 tickets.public_reply 与 public_reply_at；追加 PUBLIC_REPLY_UPDATED 事件；客户侧查询即时生效。 |
| 任意工单重新分析 | 对任意状态工单（含首次分析失败或已分析成功）提供“重新分析”按钮，请求进行中禁用防连点。 | Allocate run_no transactionally. On success publish the new analysis snapshot and retain manually assigned department and assignee. Automatic notification requires current high priority and NONE. On failure retain the prior successful snapshot. |
| 手动重试通知 | 仅当工单当前为高优先级，且通知聚合状态为 FAILED 或 UNKNOWN 时启用“重试通知”按钮；UNKNOWN 状态下点击前须弹出二次确认提示（提示该消息可能已送达，请先核对接收端）。通知为 SENT 时按钮禁用或隐藏。 | Claim only high-priority FAILED or UNKNOWN. For UNKNOWN require confirmation tied to the current attempt after checking the receiver. Reject SENDING, SENT and NONE with 409. Snapshot the current summary, department and assignee at claim time. |

### 3.3 AI 智能编排与只读工具模块

#### 3.3.1 模型接入与配置规范

- 标准环境变量配置：后端通过 MODEL_BASE_URL、MODEL_API_KEY、MODEL_NAME 三项环境变量配置 OpenAI 兼容模型服务（默认调试基线为 DeepSeek 官方 deepseek-flash，同时完全兼容宿主机 Ollama 如 http://host.docker.internal:11434/v1 及其他兼容端点）。严禁在代码中使用特定厂商私有扩展参数。

- 密钥安全与热生效：环境变量由 docker-compose.yml 从宿主机 .env 注入至 backend 容器；.env 须列入 .dockerignore 与 .gitignore，确保镜像与前端构建产物中零密钥残留。修改 .env 后执行 docker compose up -d 即可使后端读取最新模型配置。

- Use zero implicit retries and a configurable analysis deadline of 20 seconds by default, including tool execution and output handling. Cap each model call by the remaining deadline. Expiration records FAILED and preserves the ticket and partial trace. Ignore late results.

#### 3.3.2 LangGraph 受控工具编排循环

Keep the three LangGraph nodes inside AnalyzerSeam with recursion_limit=8 and at most six tool requests per run. Reuse normalized identical calls within a run. Return sanitized policy denials. Stop for infrastructure failure, deadline or exhausted limits and retain completed calls and known usage.

| 工具名称 | 入参契约 | 数据源与返回规范 | 策略与安全护栏 |
| --- | --- | --- | --- |
| query_order | order_id: str（自动 trim 转大写） | 查询 SQLite 预置 mock_orders 表。命中返回 {"exists": true, "order_id": "...", "status": "已发货/待发货"}；未命中（含 A9999）返回 {"exists": false, "order_id": "...", "message": "订单不存在"}。 | 只读策略；入参正则清洗防注入；携带 ToolExecutionContext 预留 V2 行级归属校验开关（V1 沙箱模式默认关闭归属拦截）。 |
| query_payment | order_id: str（自动 trim 转大写） | Return exists, order_id, records, successful_payment_count, total_success_amount_cents and currency. Count and sum only SUCCESS rows for the resolved order. V1 fixtures use CNY. Return exists=false for missing orders. | 只读策略；严禁提供任何退款、改价或状态修改工具；每次调用完整记录名称、入参、出参及耗时写入 tool_calls 表。 |

#### 3.3.3 提示词隔离与确定性后置校验

- Generate the category and priority prompt vocabulary from the validation constants. Keep system instructions static and send customer content and conflict context as untrusted user data.

- Use the server-resolved order ID throughout this run. Only evidence from a successful lookup of that same order in this run may support its facts or priority.

- Accept bare JSON or a single JSON code fence. Validate category, priority, summary and suggestion. The real model identifies intent and high-priority reason. Reconcile duplicate-charge priority with successful payment evidence from the same run and resolved order. Two or more successful charges plus duplicate-charge intent require high priority. One or unverified charges require medium with manual verification. Widespread outages retain an independent high-priority path. Render payment facts and pending actions from verified evidence. Reject unsupported claims of completed refunds or other invented facts before publication.

### 3.4 部门路由与紧急通知状态机模块

- 触发前提条件：仅当最新一次成功分析判定 priority == '高' 时进入紧急通知门控逻辑（包含首次提交即高优，或经重新分析由中/低升级为高优的工单）。

- 通知文案内容规范：采用飞书群机器人标准 text 协议发送，正文强制包含五大要素：工单编号、问题摘要、优先级、处理部门、负责人。

- 超时与重试硬约束：后端调用 FEISHU_WEBHOOK_URL 的 HTTP 客户端超时严格设定为 6.0 秒（满足 &lt;=10 秒上限），且显式关闭一切自动重试机制（retries=0）。

- Atomically claim the current attempt and persist SENDING and the payload snapshot before releasing the write transaction. POST once outside the transaction. Finalize only the matching attempt in a second short transaction. Atomically publish first high priority and claim its first attempt.

| 当前通知状态 | 重新分析再次判高时 | 管理员点击手动重试时 | 状态流转说明 |
| --- | --- | --- | --- |
| NONE（未发送） | 允许触发首次发送 | Reject with 409. | Claim SENDING. Post once outside the transaction. Confirmed success is SENT, proven non-delivery is FAILED, and ambiguous results are UNKNOWN. |
| SENT（已成功） | 强制跳过，绝不发送 | 接口拒绝（HTTP 409），绝不发送 | 终态永久锁定，满足零重复发送红线。 |
| FAILED（明确失败） | Never send automatically. | 允许发起单次重试 | 记录最新尝试结果；若成功转入 SENT 锁定，否则更新最新失败原因或转入 UNKNOWN。 |
| UNKNOWN（结果未知） | 严禁自动重发，保持 UNKNOWN | 需前端二次确认后允许人工单次重试 | 超时场景下游可能已落盘消息，系统不将其视为成功，也不自动补发，将决策权交给人工核对。 |

### 3.5 飞书 Webhook 仿真网关模块（feishu-mock）

作为独立容器启动，宿主机映射 9000 端口，内存维护运行模式（默认 ok）及已接收消息列表（容器重启不要求持久化历史消息）。

| 接口 | 请求格式 | 响应与行为规范 |
| --- | --- | --- |
| POST /webhook | {"msg_type": "text", "content": {"text": "..."}} | ok 模式：保存消息（含 ISO8601 接收时间与内容），返回 HTTP 200 {"code": 0, "msg": "success"}；<br>fail 模式：不保存消息，返回 HTTP 500 {"code": 500, "msg": "mock failure"}；<br>timeout 模式：立即保存消息，异步休眠 30 秒后再返回 HTTP 200 {"code": 0, "msg": "success"}（模拟已送达但上游超时结果未知）。 |
| GET /messages | 无参数 | 返回 HTTP 200，包含当前模式、消息总数 count 及全部已接收消息数组（每项含 id、received_at、msg_type、text）。 |
| POST /mode | {"mode": "ok" \| "fail" \| "timeout"} | 切换网关运行模式，非法值返回 HTTP 422；切换成功返回 HTTP 200 {"mode": "..."}。 |

## 4. 数据模型设计（SQLite WAL）

数据库文件挂载至 Docker Named Volume（如 /app/data/tickets.db）。所有连接初始化强制执行 PRAGMA journal_mode=WAL; PRAGMA busy_timeout=5000; PRAGMA foreign_keys=ON;。系统启动时执行幂等建表与基础维表/沙箱数据初始化。

| 表名 | 核心字段清单 | 索引与约束说明 |
| --- | --- | --- |
| departments | id (PK: tech/after_sales/support), name, default_assignee, ai_category_key | 启动幂等预置三条部门映射；支撑默认路由与管理端下拉列表。 |
| mock_orders | order_id (PK), status, updated_at | 启动幂等预置 12 笔沙箱订单（A1001–A1012）：A1001（已发货）、A1002（待发货）为固定锚点，其余覆盖已发货/待发货与 CNY/USD/CAD 组合；不预置 A9999。 |
| mock_payments | id (PK), order_id (INDEX), amount_cents, currency, status, paid_at | 启动幂等预置 15 条支付流水：A1001（1 笔成功 ¥199）、A1002（2 笔成功各 ¥299）、A1011/A1012（各 1 笔失败后 1 笔成功）；每单仅使用一种币种。 |
| tickets | id (PK), ticket_no (UNIQUE), submission_id (UNIQUE), submission_fingerprint, customer_name, customer_email, submitted_order_id, effective_order_id, order_source, description, status, ai_category, ai_priority, ai_summary, ai_suggestion, analysis_status, analysis_error, latest_run_id, department_id, assignee_name, assignee_overridden, notification_status (NONE/SENDING/SENT/FAILED/UNKNOWN), notification_error, public_reply, public_reply_at, created_at, updated_at | 复合查询索引 (ticket_no, customer_email) 加速客户隔离查询；latest_run_id 关联最新分析快照。 |
| analysis_runs | id (PK), ticket_id (FK), run_no, trigger_type (AUTO/MANUAL), status (SUCCEEDED/FAILED), model_name, category, priority, summary, suggestion, error_message, prompt_tokens, completion_tokens, total_tokens, estimated_cost_usd, latency_ms, created_at | 唯一约束 (ticket_id, run_no)；Retain every run and completed tool call. Usage and estimated cost allow NULL. |
| tool_calls | id (PK), run_id (FK), ticket_id (FK), seq_no, tool_name, arguments_json, result_json, latency_ms, created_at | 按 run_id 聚合展示单次分析期间的工具调用链。 |
| notification_attempts | id (PK), ticket_id (FK), event_type, trigger_type, destination_id (credential-free), payload_text, status (SENDING/SENT/FAILED/UNKNOWN), http_status, error_message, latency_ms, created_at | 记录每一次告警外呼快照；与 tickets.notification_status 协同执行事务幂等保护。 |
| ticket_events | id (PK), ticket_id (FK), event_type, actor, payload_json, created_at | 统一追加写审计事件流，零侵入支撑管理端操作时间线及后续扩展。 |

## 5. 核心 REST API 接口契约

| 端侧 | 方法与路径 | 核心入参 | 响应契约与关键错误码 |
| --- | --- | --- | --- |
| 用户端 | POST /api/public/tickets | submission_id, customer_name, customer_email, description, order_id?, confirmed_order_id? | 201 PublicTicketView on first creation, 200 original receipt on matching replay, 409 for fingerprint mismatch, 422 for invalid input. Exclude internal analysis. |
| 用户端 | GET /api/public/tickets/lookup?ticket_no=...&amp;email=... | Query: ticket_no, email | 200 返回 PublicTicketView（含最新状态与 public_reply，严格剔除 AI/工具/通知字段）；404 单号或邮箱不匹配。 |
| 管理端 | GET /api/admin/tickets | Query: status?, analysis_status?, priority?, department_id?, q? | 200 返回 {kpi: {total, pending, high_priority, total_tokens, estimated_cost}, items: [...]}。 |
| 管理端 | GET /api/admin/tickets/{ticket_no} | Path: ticket_no | 200 返回完整 AdminTicketDetail（主表快照、analysis_runs 含嵌套 tool_calls、notification_attempts、ticket_events）。 |
| 管理端 | PATCH /api/admin/tickets/{ticket_no} | status?, department_id?, assignee_name?, public_reply? | 200 返回更新后的工单详情；局部更新并写入对应 ticket_events。 |
| 管理端 | POST /api/admin/tickets/{ticket_no}/reanalyze | 无必填体 | 200 返回最新工单详情（含新 run 记录及最新通知结果）；若模型异常仍返回 200 并在新 run 中体现 FAILED 状态与错误原因。 |
| 管理端 | POST /api/admin/tickets/{ticket_no}/notifications/retry | confirm_unknown: boolean and expected_attempt_id when retrying UNKNOWN | 200 with the result. 409 for SENT, SENDING, NONE or a stale confirmation. 400 for non-high priority or missing UNKNOWN confirmation. |
| 管理端 | GET /api/admin/departments | 无 | 200 返回全部预置部门及默认负责人列表。 |
| 运维 | GET /api/health | 无 | 200 返回服务健康状态、SQLite 连通性及当前配置模型名（脱敏，严禁返回密钥）。 |

## 6. 非功能性需求、部署与测试基线

### 6.1 容器编排与可观测配置

- Start the three core services with docker compose up --build. Publish Web 3000, backend debug 8000 and mock 9000 on host loopback only. Keep the mock accessible at localhost:9000.

- 持久卷管理：backend 挂载命名数据卷 ticket_data:/app/data；执行 docker compose down 后再执行 docker compose up（不附加 -v），SQLite 历史数据完整保留。

- 宿主机模型互通：backend 容器配置 extra_hosts: ["host.docker.internal:host-gateway"]，确保 Linux/macOS/Windows 下均可通过 host.docker.internal 访问宿主机本地 Ollama 服务。

- The default backend image excludes OpenTelemetry and OpenInference. The optional observability build installs them and starts Phoenix via the observability profile on loopback port 6006.

### 6.2 自动化测试验收清单（最低必选 8 项核心用例）

| 用例 ID | 测试层次 | 覆盖目标与断言要点 |
| --- | --- | --- |
| TC-01 | 领域/集成 | 通知成功幂等锁：高优工单首次通知返回 ok 后记为 SENT；再次触发重新分析判高及手动调用重试接口，断言底层发送器调用次数恒为 1，重试返回 409。 |
| TC-02 | 领域/集成 | Definitive notification failure is retryable: the mock fail mode guarantees non-delivery and returns HTTP 500, so record FAILED and the reason. After switching to ok, a manual retry succeeds and becomes SENT with a complete attempt history. A generic HTTP 500 without a non-delivery guarantee is UNKNOWN and requires receiver verification before retry. |
| TC-03 | 领域/集成 | 通知超时记为结果未知且禁自动重发：模拟网关超时（超过设定超时阈值），断言单次发送后立即标记 UNKNOWN（非 SENT/非 FAILED），底层发送器调用次数为 1（无自动重试）。 |
| TC-04 | 领域/集成 | 模型断线抗故障与恢复重析：注入异常模型适配器，断言工单成功持久化且 analysis_status=FAILED；切回正常适配器执行重新分析，断言生成新 run、记录 tool_calls 并自动分派部门。 |
| TC-05 | 接口契约 | 用户视角隔离与错邮箱拦截：验证正确单号+正确邮箱仅返回 PublicTicketView（断言响应体不含 ai_category/ai_suggestion/tool_calls 等键）；验证正确单号+错误邮箱返回 404。 |
| TC-06 | 领域/接口 | 相同内容新提交正常建单：连续提交两次完全相同的问题描述，断言生成两个不同 ticket_no 的独立工单。 |
| TC-07 | 领域/接口 | 部门与负责人独立改派保留历史：修改 department_id 与 assignee_name 后，断言 ai_category 维持原值且 ticket_events 记录改派明细；验证改派不触发额外告警。 |
| TC-08 | 工具与持久化 | 沙箱工具查询与 SQLite 重连持久性：验证 query_order/query_payment 对 A1001/A1002/A9999 返回准确事实，且关闭重建 SQLite 连接后工单与公开回复数据完好。 |

Analysis audit retains completed tool calls and known usage even when a later step fails. Unknown usage and unpriced cost remain NULL. KPI shows known totals and the number of unknown runs. The latest run status and the active successful snapshot are distinct.

Before serving traffic the sole backend marks abandoned SENDING attempts UNKNOWN and abandoned analysis FAILED. Automatic replay is disabled. Store only a credential-free notification destination ID. Redact credentials from exceptions, logs, API responses and optional tracing. Server-generated actors are system or demo_admin.

Acceptance additions: race two alert claims, write another ticket during outstanding delivery, restart after an abandoned claim, discard and recover a create response, test same-key conflict, exercise slow paths through Web port 3000, recover partial tool traces, reject wrong-order payment evidence, and verify loopback isolation and credential redaction. Check both supported model families and the optional local trace build.

## Product walkthrough and scenario acceptance \| 2026-11-27

In the default demonstration, offer editable sample complaints and submit them through the normal intake flow. Keep receipts and customer lookup limited to public information. Use the top navigation for role changes and identify the recently submitted ticket in the operator list. Display enterprise identity and mailbox controls only when their policy is active.

On the ticket detail, connect the complaint, findings from the relevant analysis run, priority, recommendation, current assignment and actual notification outcome. Keep raw tool arguments and results available for inspection. Distinguish a failed run from an earlier effective result and show the receiver observation for the same ticket separately from the sender status.

Provide a demonstration-only scenario page. Let the user carry edited wording from A1002 to A1001 and submit a second ticket. Compare actual payment counts, amounts, priority, advice and matching messages. Expected outcomes for the duplicate-charge complaint are two successful payments of CNY 299 each with a high-priority alert, and one payment of CNY 199 with medium priority and manual verification. Clearly disclose ticket creation and notifications. Report discrepancies and link each observation to its ticket.

Support CLI acceptance for ordinary inquiries, payment comparison, model outage and recovery, delivery failures and restart persistence. Reuse the original high-priority ticket to test reanalysis after successful delivery. At timeout check sender status and receiver history when available, then report the observed count over a stated interval. Run disruptive steps only in the isolated acceptance environment.

Document startup, customer and operator entry points, lookup, model credentials and verified provider options in the README. Report deterministic tests separately from live observations. Distinguish any unverified local model option. Validate the walkthrough with a first-time user and record a video of five minutes or less showing the public reply reaching the customer.
