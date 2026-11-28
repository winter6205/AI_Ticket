DOCUMENT ID: ADR-AITKT-2026-SET  \|  INTERNAL STANDARD

# AI Ticket 智能工单管理与自动化系统

## 企业架构决策记录集合（Architecture Decision Records, ADR-001 ~ ADR-007）

| 文档编号 | ADR-AITKT-2026-SET | 当前版本 | V1.1 |
| --- | --- | --- | --- |
| 文档状态 | 架构委员会已批准 | 密级分类 | 内部公开（受控） |
| 适用系统 | AI Ticket 智能工单管理与自动化系统 | 归属部门 | 企业应用架构组 |
| 生效日期 | 2026-11-26 | 适用阶段 | 立项、详细设计、研发与测试验收 |

## 文档修订记录

| 版本号 | 修订日期 | 修订说明 | 编制/评审角色 |
| --- | --- | --- | --- |
| V1.1 | 2026-11-26 | 初版基线发布，确立 V1.1 范围、业务规则、技术契约与架构决策。 | 产品经理 / 应用架构师 |

## ADR 总览索引

本文件汇编 AI Ticket 系统 V1.1 的全部核心架构决策记录（Architecture Decision Records）。每项决策均遵循标准 ADR 结构，记录决策时的技术背景、驱动约束、备选方案评估、最终裁定、架构影响及合规检查标准，作为研发团队长期演进与代码评审的权威依据。

| 编号 | 决策标题 | 状态 | 核心影响模块 |
| --- | --- | --- | --- |
| ADR-001 | 单机三容器部署拓扑与 Next.js 内置路径代理策略 | 已采纳 | 基础设施 / Docker / Web 接入层 |
| ADR-002 | 基于 FastAPI 与 LangGraph 自建轻量编排引擎 | 已采纳 | 后端核心 / AI 编排层 |
| ADR-003 | 受控参数化只读工具与策略分离模式（替代 Text-to-SQL） | 已采纳 | AI 工具层 / 数据安全边界 |
| ADR-004 | 单核心深领域模块（TicketEngine）与同步无隐式重试编排 | 已采纳 | 后端领域架构 / 外部适配器 |
| ADR-005 | 紧急通知三态状态机、数据库级幂等锁与通知通道语义解耦 | 已采纳 | 通知子系统 / SQLite 事务层 |
| ADR-006 | SQLite WAL 持久化、版本化分析追踪与追加式事件审计流 | 已采纳 | 数据存储层 / 后台管理与审计 |
| ADR-007 | 双轨可观测性与本地按需遥测架构（SQLite 内生统计 + OTel/Phoenix Profile） | 已采纳 | 可观测性 / 成本度量 / 运维编排 |

## ADR-001: 单机三容器部署拓扑与 Next.js 内置路径代理策略

| 属性 | 内容 | 属性 | 内容 |
| --- | --- | --- | --- |
| 决策编号 | ADR-001 | 当前状态 | 已采纳（Accepted） |
| 决策日期 | 2026-11-26 | 影响范围 | docker-compose.yml、Next.js 路由配置、云端公网扩展边界 |

### 1. 背景与问题陈述（Context）

系统定位于单机可一键部署的轻量化企业工单应用，后端采用本地嵌入式 SQLite 存储，同时要求独立运行前端页面、业务后端及暴露宿主机 9000 端口的飞书仿真网关。在接入层设计上，需要确定是否引入独立的负载均衡或反向代理容器（如 Nginx、Traefik 或云 CLB 单机替代组件），以及各进程是否合并为单容器运行。

### 2. 决策驱动因素（Decision Drivers）

- 支持标准单机一键拉起（docker compose up --build），避免占用宿主机 80/443 端口造成环境冲突。

- 消除浏览器前后端跨域（CORS）配置复杂度，且不引入额外的网关超时断点。

- 修改后端 .env 环境变量重启后端容器时，不得连带重启飞书仿真网关导致内存中已采集的告警消息丢失。

- Support trusted local demos and controlled-network access. Anonymous public paid submissions are outside V1 scope.

### 3. 备选方案评估（Considered Options）

- 方案 A：将前端、后端与仿真网关打包为单一容器运行（通过 supervisord 管理多进程）。

- 方案 B：在 Docker Compose 内新增独立 Nginx 反向代理容器作为统一入口，转发前端与后端流量。

- Next.js rewrites forward API traffic inside Compose. Host listeners are loopback only.

### 4. 最终架构裁定（Decision Outcome）

> ADR-001 核心裁定

> Keep Next.js rewrites and three containers. Bind all host ports to loopback. Controlled remote access must protect admin pages and APIs through a trusted entry point. Keep the mock endpoints private.

### 5. 影响与架构权衡（Consequences）

### 5.1 正向收益（Positive）

- 容器职责边界清晰，更新 .env 仅重建 backend 容器，完全保留 feishu-mock 运行态与数据卷。

- 省去维护 Nginx 配置与代理超时调优成本，默认端口无 80/443 冲突。

- The same Compose configuration supports local development and controlled acceptance on one host.

### 5.2 约束与权衡（Negative &amp; Trade-offs）

- SQLite 单机文件锁特性决定了后端不支持横向多副本负载均衡（属于当前单机定位下的既定约束）。

- 若未来演进为多节点高可用集群，需在前端之前补齐独立 L7 网关并将数据库迁移至 PostgreSQL。

### 6. 合规与验收验证标准（Verification）

验证 docker compose up --build 正常启动三个独立容器；验证浏览器仅访问 :3000 即可完成全部 /api/* 交互无 CORS 报错；验证修改 .env 执行 docker compose up -d 不重启 feishu-mock 容器。

## ADR-002: 基于 FastAPI 与 LangGraph 自建轻量编排引擎

| 属性 | 内容 | 属性 | 内容 |
| --- | --- | --- | --- |
| 决策编号 | ADR-002 | 当前状态 | 已采纳（Accepted） |
| 决策日期 | 2026-11-26 | 影响范围 | 后端技术选型、AI Agent 编排层架构 |

### 1. 背景与问题陈述（Context）

系统同时包含高确定性的业务状态机（抗断线先落库、事务级通知幂等锁、客户视角数据裁剪）以及有限步数的 AI 工具调用（2 个只读工具、3 分类与 3 级优先级结构化输出）。架构选型上需明确：是在成熟开源自主 Agent 项目（如 DeepSeek Harness 等通用 Agent 运行时）基础上二次开发，还是采用主流后端与编排框架自主构建。

### 2. 决策驱动因素（Decision Drivers）

- 核心业务不变量与错误处理（断线降级、精确超时、严格幂等）必须 100% 透明可控。

- 后端与前端技术栈需职责单一、易于编写确定性自动化测试。

- 支持无侵入替换任意 OpenAI 兼容模型服务端点（云端 API 或本地 Ollama），并方便后续扩展新工具与推理节点。

### 3. 备选方案评估（Considered Options）

- 方案 A：基于通用开源自治 Agent 项目（如 DeepSeek Harness / Cordis 插件运行时）二次开发。

- 方案 B：基于 Python FastAPI 自建业务后端，AI 编排层采用原生 OpenAI SDK 手写循环。

- 方案 C：基于 Python FastAPI 自建业务后端，在独立的 AnalyzerSeam 内部采用 LangChain（langchain-openai）+ LangGraph 实现受控状态图编排。

### 4. 最终架构裁定（Decision Outcome）

> ADR-002 核心裁定

> 采纳方案 C。自主搭建 FastAPI 业务后端掌控全部确定性事务，在独立的分析适配器模块内采用 LangChain + LangGraph 编排三节点图（agent_node &lt;-&gt; tool_node -&gt; finalize_node）。严禁将业务持久化、通知发送等副作用逻辑塞入 LangGraph 节点中。

### 5. 影响与架构权衡（Consequences）

### 5.1 正向收益（Positive）

- 避免了改造重型开源自治 Agent 运行时带来的异构运行时维护负担与生命周期冲突。

- LangGraph 提供原生的递归步数熔断（recursion_limit）、标准 Tool 契约绑定及回调钩子，兼顾简洁性与后期多步推理扩展能力。

- ChatOpenAI 原生支持 OpenAI 兼容协议，无缝适配云端模型与本地 Ollama。

### 5.2 约束与权衡（Negative &amp; Trade-offs）

- 需管控 LangChain/LangGraph 依赖版本锁定，避免上游次版本接口变动导致构建漂移。

- 要求团队严格遵守模块边界，防止业务逻辑向图节点渗透。

### 6. 合规与验收验证标准（Verification）

验证后端仅依赖固定版本依赖清单即可构建；验证图执行受 recursion_limit 保护；验证替换 MODEL_BASE_URL 与 MODEL_NAME 无需修改任何编排代码。

## ADR-003: 受控参数化只读工具与策略分离模式（替代 Text-to-SQL）

| 属性 | 内容 | 属性 | 内容 |
| --- | --- | --- | --- |
| 决策编号 | ADR-003 | 当前状态 | 已采纳（Accepted） |
| 决策日期 | 2026-11-26 | 影响范围 | AI 工具接口层、数据安全与提示词注入防护 |

### 1. 背景与问题陈述（Context）

系统需要让大语言模型根据客户提交的非结构化问题描述，按需查询订单状态与支付流水记录以核实事实。技术实现上有两类典型路线：接入通用 Text-to-SQL 组件由模型生成 SQL 查询数据库，或向模型暴露受控的参数化只读业务工具函数。

### 2. 决策驱动因素（Decision Drivers）

- 工单问题描述来自不可信外部用户输入，天然面临提示词注入（Prompt Injection）风险。

- 工具调用契约明确限定为只读点查（query_order、query_payment），且须清晰留存可读的参数与返回审计记录。

- 需为生产环境演进预留基于当前请求上下文的行级归属鉴权（Authorization）扩展位，同时不破坏初期沙箱数据集的无归属验证逻辑。

### 3. 备选方案评估（Considered Options）

- 方案 A：接入 Text-to-SQL 工具，向模型暴露数据库 Schema 并执行模型生成的只读 SQL。

- 方案 B：硬编码只读工具函数，直接暴露给模型调用，不设执行上下文与策略层。

- 方案 C：封装严格参数化的只读业务工具（query_order、query_payment），并在工具执行接缝处引入 ToolExecutionContext 与可插拔 ToolPolicy，实现“鉴权策略与工具执行分离”。

### 4. 最终架构裁定（Decision Outcome）

> ADR-003 核心裁定

> 采纳方案 C，明确否决 Text-to-SQL。底层数据库表结构对大模型完全黑盒，模型仅负责语义理解与订单号实体提取，查询语句 100% 由服务端参数化 SQL 执行。执行层接收由服务端注入的 ToolExecutionContext（含工单号、提交邮箱、调用角色），经由 ToolPolicy 校验（V1 启用只读校验、入参清洗与调用频次限制；V2 生产态通过配置切换启用订单归属邮箱强校验，无需改动工具接口签名）。

### 5. 影响与架构权衡（Consequences）

### 5.1 正向收益（Positive）

- 彻底消除 SQL 语法幻觉、慢查询拖垮 SQLite 及通过注入构造任意 SELECT 越权拖库的风险。

- 工具调用日志结构高度规整，天然满足管理端审计展示要求。

- 策略与执行解耦，生产化鉴权升级对上层编排与提示词零侵入。

### 5.2 约束与权衡（Negative &amp; Trade-offs）

- 无法直接回答开放式跨表统计型提问（该类需求属于内部 BI 场景，不在本工单核查范围内）。

- 每新增一类业务核查能力需显式注册新的参数化工具函数。

### 6. 合规与验收验证标准（Verification）

验证提示词注入样本无法触发越权查询或写操作；验证仅存在只读查询工具注册项；验证单元测试可独立注入严格归属策略验证拦截行为。

## ADR-004: 单核心深领域模块（TicketEngine）与同步无隐式重试编排

| 属性 | 内容 | 属性 | 内容 |
| --- | --- | --- | --- |
| 决策编号 | ADR-004 | 当前状态 | 已采纳（Accepted） |
| 决策日期 | 2026-11-26 | 影响范围 | 后端包结构、接口设计、外部网络调用可靠性 |

### 1. 背景与问题陈述（Context）

中小型业务后端容易陷入两种极端：一是在路由层直接堆砌 SQL 与外部 HTTP 调用导致逻辑失控；二是套用过深的传统多层 CRUD（Controller/Service/Manager/Repository）制造大量浅层透传包装，反而把核心业务不变量拆散。同时需明确提单分析链路采用同步执行还是异步消息队列。

### 2. 决策驱动因素（Decision Drivers）

- 将高风险业务不变量（先落库抗断线、通知幂等门控、客户视角字段隔离）收口于单一高内聚模块，降低维护与测试成本。

- 只在存在真实多实现替换需求的边界切分抽象接缝（Seam），杜绝单实现假想抽象。

- 精确控制外部网络故障与超时语义，杜绝 SDK 隐式重试破坏幂等性或拉长断线响应。

### 3. 备选方案评估（Considered Options）

- 方案 A：经典四层分层架构 + Celery/Redis 异步任务队列处理 AI 分析与通知。

- 方案 B：以单一深领域模块 TicketEngine 封装全部生命周期不变量与 SQLite 持久化，仅对外切分 AnalyzerSeam 与 NotifierSeam 两个真实接缝，采用同步请求-响应执行，并强制关闭全部外部客户端隐式重试。

### 4. 最终架构裁定（Decision Outcome）

> ADR-004 核心裁定

> 采纳方案 B。HTTP 路由层仅做参数校验与 DTO 映射；TicketEngine 对外提供极窄且语义完备的领域接口，所有核心不变量在内部强制执行。仅在两个存在明确双适配器（生产适配器 + 测试替身/多渠道实现）的位置定义 Seam：AnalyzerSeam（LangGraphAnalyzerAdapter / FakeAnalyzerAdapter）与 NotifierSeam（FeishuWebhookAdapter / StubNotifierAdapter）。SQLite 持久化不设抽象仓储接口，自动化测试直接基于临时 SQLite 文件跨越 TicketEngine 接口执行端到端验证。LLM 客户端与 Webhook 客户端均强制配置 max_retries=0。

### 5. 影响与架构权衡（Consequences）

### 5.1 正向收益（Positive）

- 极高的接口深度（Depth）与变更局部性（Locality），核心业务规则一目了然。

- Synchronous orchestration keeps the demo deployable without a worker queue. Database state guards concurrent requests.

- 自动化测试零内部 Mock 脆弱性，毫秒级验证全部关键状态转换。

### 5.2 约束与权衡（Negative &amp; Trade-offs）

- Use a configurable analysis deadline, initially 20 seconds, and a separate 6-second delivery deadline. Set the tested proxy timeout above both plus database and response overhead. Persist a unique submission key and fingerprint with each ticket so an ambiguous response can be recovered without repeating effects.

- 若未来日工单量跃升至数万级并出现高并发峰值，需将 AI 分析解耦至持久化异步队列。

### 6. 合规与验收验证标准（Verification）

验证全部业务不变量测试仅通过 TicketEngine 公开接口完成；验证 LLM 断线时毫秒级落盘分析失败状态且无重试延迟；验证超时网关仅收到恰好 1 次 HTTP 请求。

## ADR-005: 紧急通知三态状态机、数据库级幂等锁与通知通道语义解耦

| 属性 | 内容 | 属性 | 内容 |
| --- | --- | --- | --- |
| 决策编号 | ADR-005 | 当前状态 | 已采纳（Accepted） |
| 决策日期 | 2026-11-26 | 影响范围 | 通知子系统、SQLite 并发事务、管理端改派联动 |

### 1. 背景与问题陈述（Context）

外部 Webhook 调用属于典型的跨网络副作用操作，除成功与明确返回错误外，必然存在“请求已送达下游但响应超时（In-doubt State）”的悬挂场景。若缺乏强一致状态治理，极易因自动重试、并发点击或重新分析引发重复告警骚扰，或误判超时为失败/成功。同时，人工改派部门/负责人时也需厘清是否触发通知。

### 2. 决策驱动因素（Decision Drivers）

- 已确认发送成功的紧急通知必须实现物理级防重，任何重新分析或手动重试均不得产生第二条消息。

- 下游超时（超过 10 秒上限，如仿真网关 30 秒延迟）必须独立建模为“结果未知”，严禁当作成功，严禁自动重发。

- 未来可能需要支持转派站内提醒或钉钉/企微等多渠道，避免初期设计把渠道协议与告警语义焊死。

### 3. 备选方案评估（Considered Options）

- 方案 A：仅区分成功/失败二态，超时归入失败并配置后台定时自动重试。

- 方案 B：内存标志位防重 + 三态枚举，改派负责人时同步重发飞书群告警。

- Use NONE, SENDING, SENT, FAILED and UNKNOWN, with SENDING as the durable claim and SENT as a permanent terminal state.

### 4. 最终架构裁定（Decision Outcome）

> ADR-005 核心裁定

> Claim the current attempt in a short write transaction and persist its payload. Commit before sending a single POST with a 6-second deadline. Finalize the matching attempt in a separate transaction. Automatic claims require high priority and NONE. Manual claims require high priority and FAILED or UNKNOWN. UNKNOWN requires receiver verification tied to the current attempt. Before accepting traffic, the sole backend converts abandoned SENDING attempts to UNKNOWN without replay. Only verified non-delivery is FAILED. Mock fail explicitly guarantees non-delivery.

### 5. 影响与架构权衡（Consequences）

### 5.1 正向收益（Positive）

- SQLite serializes claim ownership. A confirmed SENT stays final. An UNKNOWN outcome can require operator reconciliation at the receiver.

- 如实呈现分布式调用的不确定性（UNKNOWN），把风险判断交由人工闭环。

- 事件类型与通道适配器解耦，V2 扩展站内改派提醒或多 IM 通道无需重构核心幂等锁。

### 5.2 约束与权衡（Negative &amp; Trade-offs）

- 在极端“发送中进程崩溃”场景下需依赖人工通过管理端核实；对单机演示与中小规模团队完全可接受。

- Manual resending of an UNKNOWN outcome requires receiver verification. Delivery may already have occurred.

### 6. 合规与验收验证标准（Verification）

自动化测试全覆盖 SENT 锁定、FAILED 可重试、UNKNOWN 禁自动重发三态；集成验收通过仿真网关 ok/fail/timeout 模式核对 /messages 精确条数。

## ADR-006: SQLite WAL 持久化、版本化分析追踪与追加式事件审计流

| 属性 | 内容 | 属性 | 内容 |
| --- | --- | --- | --- |
| 决策编号 | ADR-006 | 当前状态 | 已采纳（Accepted） |
| 决策日期 | 2026-11-26 | 影响范围 | 数据库 Schema 设计、持久化配置、审计追溯模型 |

### 1. 背景与问题陈述（Context）

系统采用 SQLite 持久化全部业务与审计数据，且存在“重新分析覆盖结果”、“管理员独立改派部门与负责人”及“高并发管理端刷新读取叠加写入”等典型场景。如果采用单表原地覆盖设计，会导致历史分析与工具调用轨迹丢失、改派覆盖 AI 原始分类无法追溯，且默认 SQLite 日志模式易触发锁表报错。

### 2. 决策驱动因素（Decision Drivers）

- 支持容器重启（docker compose down 后再 up）后全部业务与审计数据 100% 保留。

- 支持任意工单多次重新分析，同时完整保留历史历次分析结果、失败原因与对应工具调用明细。

- 支持管理端自由独立修正部门与负责人而不破坏 AI 初始分类记录，并具备轻量可追溯的操作动态。

### 3. 备选方案评估（Considered Options）

- 方案 A：单张 tickets 宽表原地覆盖 AI 分析结果，工具调用存 JSON 数组字段，操作变更在主表追加多个历史字段。

- 方案 B：启用 SQLite WAL 模式，主表仅存当前生效快照（保留 ai_category 原始值），拆分版本化 analysis_runs + tool_calls 子表，并引入统一追加写的 ticket_events 事件表。

### 4. 最终架构裁定（Decision Outcome）

> ADR-006 核心裁定

> 采纳方案 B。连接初始化统一开启 WAL、5 秒忙等超时与外键约束，数据库落盘至 Docker Named Volume。每次分析创建递增 run_no 的 analysis_runs 记录并关联当次 tool_calls；状态流转、部门/负责人改派、公开回复更新及人工重试统一向 ticket_events 追加结构化事件。用户端查询通过独立的 Pydantic PublicTicketView DTO 执行服务端字段白名单输出。

### 5. 影响与架构权衡（Consequences）

### 5.1 正向收益（Positive）

- WAL 模式大幅提升读写并发稳定性，避免管理端轮询或刷新与写操作冲突导致 SQLITE_BUSY。

- 版本化 Run 完整呈现“断线失败 -&gt; 恢复重析成功”的因果审计链。

- 追加式 ticket_events 避免主表字段膨胀，天然为后续 SLA 统计与消息订阅提供事件源。

### 5.2 约束与权衡（Negative &amp; Trade-offs）

- 相较单宽表多出 4 张规范化关联表，详情查询需执行少量关联查询（单机 SQLite 毫秒级，无性能压力）。

### 6. 合规与验收验证标准（Verification）

执行容器 down/up 验证全部表记录无损留存；验证多次重析后历史 run 及 tool_calls 均可查；验证独立改派后 ai_category 不变且生成 ASSIGNEE_CHANGED 事件。

## ADR-007: 双轨可观测性与本地按需遥测架构（SQLite 内生统计 + OTel/Phoenix Profile）

| 属性 | 内容 | 属性 | 内容 |
| --- | --- | --- | --- |
| 决策编号 | ADR-007 | 当前状态 | 已采纳（Accepted） |
| 决策日期 | 2026-11-26 | 影响范围 | 可观测性架构、Token 成本度量、容器编排 Profile |

### 1. 背景与问题陈述（Context）

AI 应用运行时需要同时满足两类观测需求：一是产品功能强制要求的工单级业务审计（工具入参出参、失败原因、基础成本统计）；二是研发与运维所需的深度链路追踪（Prompt 检视、节点耗时分布、模型 Token 成本监控）。若默认在 Compose 中拉起完整自托管观测套件（如依赖多数据库的商业开源平台），会显著拖慢启动速度并增加资源门槛；同时出于数据主权与内网安全考量，不应强依赖外部云端 SaaS 密钥。

### 2. 决策驱动因素（Decision Drivers）

- Default startup runs only three core containers and requires no tracing service or account.

- 业务审计与基础 Token 成本在离线环境下必须开箱即用且持久化留存。

- 提供零厂商锁定的专业 AI 链路可视化与成本分析扩展通道，支持本地一键开启。

### 3. 备选方案评估（Considered Options）

- 方案 A：在默认 docker-compose.yml 中集成自托管 Langfuse 全套组件（含 Postgres、ClickHouse、Redis、MinIO）。

- 方案 B：强绑定外部云端可观测 SaaS 平台，要求配置云端 API Key。

- SQLite provides persistent audit. The optional instrumented build pairs with Phoenix through the observability profile.

### 4. 最终架构裁定（Decision Outcome）

> ADR-007 核心裁定

> Keep SQLite audit and KPI enabled by default. Install tracing dependencies only in the optional observability backend build. The profile exposes Phoenix on loopback. Redact credentials before export and isolate export failures from ticket processing.

### 5. 影响与架构权衡（Consequences）

### 5.1 正向收益（Positive）

- 兼顾极致轻量化默认部署与生产级专业 AI 可观测能力，零云端密钥泄漏风险。

- 采用 OTel 开放标准协议，彻底避免可观测性厂商锁定。

- L1 内生数据直接服务于管理端日常运营，离线状态亦无功能残缺。

### 5.2 约束与权衡（Negative &amp; Trade-offs）

- L1 估算成本依赖静态维护的模型单价配置字典，若更换新模型需同步更新单价配置。

- 使用 L2 看板需开发者显式附加 --profile observability 参数启动。

### 6. 合规与验收验证标准（Verification）

验证默认启动仅存在 3 个运行中容器且管理端正常展示 Token/估算成本及工具日志；验证启用 observability profile 后单次工单分析完整生成 LangGraph OTel Trace 并呈现于本地 Phoenix 看板。

ADR-002 and ADR-003 — Analysis contract. Keep the types from the model framework inside AnalyzerSeam. Cap each run at six tool requests. Reuse same-run results for identical normalized requests and count them against the cap. Return sanitized structured denials for rejected arguments. Terminate on infrastructure failure, exhaustion or deadline while retaining completed calls and known usage. Build enum validation and prompt instructions from the same constants. Keep dynamic ticket text in the user message. Use the two read-only tool contracts as the data-source extension point, with SQLite as the sole adapter.

ADR-003 and ADR-006 — Facts and audit. Bind evidence to the current run and server-resolved order. Count successful payments in the tool. Keep ticket, run and attempt IDs. Allocate run numbers transactionally. Preserve the effective successful snapshot on failure. Record unknown usage and cost as NULL and show incomplete totals. Source the audit actor from server-side ActorContext. Store no raw failure output or Webhook credentials.

Non-Goals — Keep SQLite and exact lookups. Defer vectors, RAG, FTS, independent semantic models, Text-to-SQL, extra data adapters, cross-ticket result caches, chat state, external trace IDs, prompt version fields, raw failure samples, fixed random numbering, application SSO/RBAC, distributed rate limiting, queues, checkpoints, multiple replicas and a different graph runtime. V1 has two sandbox tools, one backend and no corpus, chat or anonymous public service. Existing record IDs support business audit.

Upgrade Triggers — Revisit vectors after the first approved semantic retrieval use case, FTS after three target-load runs breach the search target, and storage after two writable replicas are required or short transactions fail write acceptance. Revisit adapters with a second real source and shared metrics when two consumers disagree on an approved definition. Require trusted identity and ownership authorization before the first real data source. Revisit caching with the first approved static case with freshness and savings targets, and chat with the first approved multi-turn case. Revisit trace correlation after one unresolved cross-service incident, prompt versioning when two versions require comparison, and sanitized diagnostic snippets after one reproduced error remains undiagnosable. Revisit numbering and anti-guessing before anonymous public lookup, and spend admission before anonymous paid inference. Revisit queues after three target-load runs fail from queueing or durable resume is required, checkpoints with the first approved resume requirement, and the SDK only when an essential model cannot pass compatibility within the existing adapter.

## ADR-008 \| Isolate disruptive acceptance runs

Context. The notification simulator has one delivery mode and one in-memory inbox per process. Changing the mode during a concurrent manual walkthrough can alter the outcome of an unrelated ticket. Restarting shared containers also interrupts the walkthrough.

Decision. Keep the default demonstration and optional enterprise deployment on one main branch. Run model outages, simulator mode changes and restart exercises in a separate Compose project with its own host ports, SQLite volume and simulator. A host-side runner owns disruptive operations and cleanup, including restoration of the prior configuration and simulator mode on handled failures.

Consequences. Acceptance requires additional local resources and a separate startup procedure. Verify isolation by running a normal submission in the default environment during an acceptance fault. Ordinary walkthroughs continue to use real submissions and identify receiver evidence by ticket number.

## ADR-009 \| Additive SSE Reanalysis Stream and Demo-Only Simulator Fault Controls

Status: Accepted (2026-11-27)

Context. Synchronous analysis execution (ADR-004) keeps single-host deployment simple and preserves deterministic SQLite transaction boundaries, but leaves operators waiting behind a static spinner during manual reanalysis without visibility into live LangGraph tool lookups and validation steps. Separately, ADR-008 isolates automated fault-injection runs into a dedicated Compose project, while interactive demo operators still need a safe, browser-accessible way to observe `FAILED` retry and `UNKNOWN` timeout reconciliation against the local `feishu-mock` container without issuing host CLI commands.

Decision.
1. Preserve the existing synchronous `POST /api/admin/tickets/{ticket_no}/reanalyze` contract unchanged. Add an additive operator-only Server-Sent Events (SSE) endpoint (`POST /api/admin/tickets/{ticket_no}/reanalyze/stream`) that observes progress callbacks from `TicketEngine` and `AnalyzerSeam` during execution. All persistence, single active-analysis 409 locking, deadline enforcement, `max_retries=0`, and notification state-machine transitions remain owned by `TicketEngine` in short SQLite WAL transactions; no worker queue or checkpoint store is introduced.
2. Extend the demo-only server-side receiver proxy in Next.js to allow inspecting and switching the fixed internal `feishu-mock` delivery mode (`ok` / `fail` / `timeout`) strictly when `AUTH_MODE=demo`. The route never accepts caller-supplied upstream URLs, returns HTTP `404` when `AUTH_MODE=enterprise`, displays a persistent UI indicator whenever the demo simulator is in a non-`ok` mode, and never interacts with the isolated acceptance Compose project (`scripts/docker-compose.walkthrough.yml`).

Consequences. Operators gain real-time visibility into AI tool calls, validation, routing, and notification outcomes without breaking existing clients, tests, or ADR-004 simplicity. Demo fault drills are self-contained inside the browser while enterprise deployments retain strict read/auth isolation and automated acceptance runs remain isolated under ADR-008. Because the demo simulator mode is process-global within the default Compose stack, concurrent demo browser sessions share that simulator state; the persistent non-`ok` banner mitigates accidental carry-over.

Amendment (2026-11-28). In `AUTH_MODE=demo`, surface inline single-click `ok` / `fail` / `timeout` toggles directly in the compact fault-drill header bar instead of hiding them behind a collapsed toggle. Explanatory mode notes may remain collapsible, while the persistent non-`ok` warning banner, `AUTH_MODE=enterprise` omission/`404` boundary, and ADR-008 isolation remain unchanged.

## ADR-010 \| Cold-Start Demo Warmup via Real Intake Pipeline and Frozen-Lockfile Packaging Preflight

Status: Accepted (2026-11-28)

Context. A fresh SQLite volume initializes with sandbox orders (`A1001`, `A1002`) and three departments, but zero tickets. Pre-seeding static tickets in SQLite violates the live-model triage invariant and contaminates acceptance counts (`tickets`, `analysis_runs`, and `feishu-mock` `/messages`), whereas an empty `/admin` queue slows first-time interactive walkthroughs. Separately, all three service Dockerfiles enforce frozen dependency installs (`uv sync --frozen`, `pnpm install --frozen-lockfile`), so ad-hoc source exports that drop lockfiles break `docker compose up --build`.

Decision.
1. Keep fresh SQLite startup strictly free of pre-seeded static tickets. In `AUTH_MODE=demo` only, allow the `/admin` empty-database guidance card to expose an explicit, user-triggered live sample intake action that submits sandbox scenarios (`A1002` duplicate charge and `A1001` single charge) through the real `POST /api/public/tickets` endpoint using fresh `submission_id` values. Every resulting ticket, tool trace, validation decision, and Feishu notification is produced by the live configured model and `TicketEngine` with zero hardcoded AI outputs, zero backend shortcuts, and zero auto-execution on page load. Omit the control completely in `AUTH_MODE=enterprise`.
2. Preserve frozen lockfile enforcement in `backend/Dockerfile`, `feishu-mock/Dockerfile`, and `frontend/Dockerfile`. Guard release packaging with a deterministic preflight script that verifies required tracked lockfiles (`backend/uv.lock`, `feishu-mock/uv.lock`, `frontend/pnpm-lock.yaml`), `.env.example` keys, exclusion of tracked secret/local artifacts (`.env` variants, `local-only/`, `.playwright-cli/`), and a clean working-tree state for `frontend/tsconfig.tsbuildinfo` before exporting an archive.

Consequences. Acceptance runs and clean-volume deployments retain deterministic zero-ticket startup and reproducible builds. Demo operators landing on `/admin` can populate real comparative tickets in one click without leaving the workbench, accepting real LLM latency and token usage only when explicitly requested.

Amendment (2026-11-28). Expand the idempotent sandbox fixture dataset from two anchor orders to 12 read-only orders (`A1001`–`A1012`) covering shipped and awaiting-shipment fulfillment in CNY, USD, and CAD, including two failed-then-successful payment histories. `A1001`, `A1002`, and the absent `A9999` remain walkthrough anchors, each order keeps one currency because `query_payment` sums successful amounts, and the zero-ticket startup, live-model-only intake, and enterprise omission invariants are unchanged. The customer demo quick-fill set grows to five editable scenarios whose `A1002`/`A1001` payment inputs are shared verbatim with the admin empty-queue sample runner.

