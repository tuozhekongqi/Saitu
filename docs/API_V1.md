# 本地工作台接口 v1

> 早期接口设计记录。当前接口和参数见 [服务实现](../contest/server.py) 和 [运行指南](../README.md)。

API 前缀 `/api`，仅同源本地使用；UTF-8 JSON。正常返回对象，错误为 `{error:{code,message}}`。前端不得假造成功或运行百分比。金额字段单位为 USD，标记为 API 标价估算，不冒充账单。

## 入口与读接口

- `GET /api/bootstrap` → `{token,capabilities,projects,budget}`。保存 token，后续写请求头 `X-Contest-Token: token`。capabilities 包含 `model:{available,model,reason}`、`browser:{available,reason}`、`deployment:'local'`、`submission:{available:false,reason}`；budget 为 `{unit:'USD',basis,spent,reserved,unknown}`。projects 为项目摘要数组。
- `GET /api/projects` → `{projects:[...]}`。
- `GET /api/projects/{id}` → 完整项目对象：`{id,title,brief,kind,phase,revision,spec_hash,created_at,updated_at,budget_limit,spent,reserved,unknown,last_error,proposal,attempts,events,job,artifact}`。
- 摘要包含上述基础字段，不含 attempts/events。proposal 为 `{title,description,requirements:string[],deliverables:string[],limitations:string[]}`。
- attempts 项为 `{id,number,status,model,cost_usd,created_at,validation,error}`；validation 可以为 null，或 `{passed,checks:[{name,passed,detail}],screenshots:string[],...}`。error 可为 null。
- events 项为 `{id,type,message,created_at,details}`；按发生顺序。job 为 null 或 `{id,status,stage,attempt_id,lease_until,cancel_requested}`。
- artifact 为 null 或 `{attempt_id,manifest_hash,files:[{name,sha256,bytes}],validation,package_url,preview_url,accepted}`。
- `GET /api/projects/{id}/preview` → 当前已验收 HTML，响应 CSP sandbox，前端必须用 `<iframe sandbox="allow-scripts">` 嵌入，不加 allow-same-origin。
- `GET /api/projects/{id}/package` → 校验清单后下载 ZIP；未 ready/accepted 或内容改变时返回错误。
- `GET /api/projects/{id}/evidence/{filename}` → 当前产物的 screenshot/验证文件，只允许后端白名单名称。截图路径由 validation.screenshots 给出，仅取文件名。

## 写接口

### 实际状态枚举与字段补充

- `phase`：`draft`、`approved`、`queued`、`generating`、`verifying`、`ready`、`accepted`、`blocked`、`cancelled`。打包阶段仍显示 `verifying`，细分阶段见 job。
- `job.status`：`queued`、`running`、`done`、`blocked`、`cancelled`。只有前两项表示任务活跃；`done` 表示执行完成，不代表用户总审或投稿。
- `job.stage`：`generate`、`verify`、`package`；`attempt.status`：`generating`、`generated`、`passed`、`failed`。
- `lease_until` 是 Unix 秒，界面若显示需乘以 1000 后传给 JavaScript Date；它仅供技术诊断，不作为任务剩余时间。
- `last_error`、`attempt.error` 为字符串或 null。blocked 是否可恢复仍由服务端核对；费用未知不允许新生成，验证环境故障可修复后重新验证已有产物。
- 预览和下载按 URL path 处理，允许 `?v=manifest_hash`。全局费用是 bootstrap 时刻快照，项目费用由详情实时返回。

所有写入使用 POST、`Content-Type: application/json` 和 token。除创建外，包含当前 `revision`，过期返回 409 `STALE_REVISION`，前端刷新并让用户查看最新状态，不能静默重试批准。

- `POST /api/projects` body `{title?,budget_limit?}` → 新项目对象，201。整合版预算默认 1,000 USD，范围 1 至 1,000,000 USD。创建时传入的金额优先，并计入待审批的方案摘要。
- `POST /api/projects/{id}/approve` body `{revision,spec_hash}` → 项目。批准立项与限定预算，draft 可用。
- `POST /api/projects/{id}/run` body `{revision}` → 项目。approved 或可恢复的 blocked 可用；进行中重复请求返回原任务，不产生第二个收费任务。后台自动执行生成、验证、预算内修复和打包。
- `POST /api/projects/{id}/cancel` body `{revision}` → 项目。排队任务取消；运行任务请求安全停止，显示取消中直到 worker 实际处理，保留已发生费用和产物。
- `POST /api/projects/{id}/accept` body `{revision,manifest_hash}` → 项目。仅 ready 可用；表示接受此交付版本，不发送到赛事网站。

## 前端行为

- 项目运行时每 2 秒查询详情；超时或断连显示状态未更新，保留最近数据。轮询失败不发起新 run。切换项目时避免旧请求覆盖新选择。
- 页面至少包含项目列表/创建入口、方案与立项审核、真实阶段与事件、独立检查结果、成果预览和下载/总审。无项目提供真实创建入口，不默认塞入已成功案例。
- 完整产品的未来功能可在概览说明，但未接入的自动找赛、云端、报名与投稿必须明确不可用，不能设置假成功按钮。
- 字段 unknown/reserved 为金额数值；有未知费用时解释需要对账，禁止自动再次生成。没有账单校正界面时不要虚构入口。
- 用户无需理解租约、内部 SQL 或模型 JSON；详细技术证据按需展开。模型成本注明“API 标价估算”。
