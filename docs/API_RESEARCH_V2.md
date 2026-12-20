# 画像与规则资料接口 v2

> 早期接口设计记录。当前接口和参数见 [服务实现](../contest/server.py) 和 [运行指南](../README.md)。

兼容 API_V1.md。仍使用 GET /api/bootstrap 取得 token，POST 附 JSON Content-Type 与 X-Contest-Token。除创建外写入必须带当前整数 revision；过期返回 409 STALE_REVISION，不能自动重试确认。未知字段忽略或报错，不作模型指令执行。

## 页面与边界

新增 `/research` 资料工作台，原 `/` 研发工作台不改业务逻辑。两页互相导航。首版手动选择来源，尚无全网搜索、定时采集、真实报名或投稿。提取的是待核验线索；人工摘录不等于远程获取，用户标记官方来源不等于程序独立认证。规则确认不批准研发、报名或投稿。

## 画像

- GET `/api/profile` → `{revision,updated_at,profile}`。
- 画像视图编辑关注方向、参赛形式及所在地区。新客户端随画像提交 `participation_format`，取值 `any`、`online`、`offline` 或 null（未设置）。服务端据此同步旧字段 `online_only`。旧画像的 true 显示为线上，false 显示为都行，null 保持未设置。旧版数据中的其他字段随原版本保留。
- POST `/api/profile` body `{revision,profile:{display_name,student_status,location,weekly_hours,monthly_budget_cny,topics,online_only}}` → 同形对象。
- display_name/location 字符串，最多80字；student_status=`unknown|student|not_student`；weekly_hours=null或0—168数值；monthly_budget_cny=null或1—10000数值，仅个人预算目标，不是费用执行账；topics为最多10个非空字符串（每个40字以内）；online_only=null/true/false。缺失身份字段保持未知。
- 初始画像 revision=1，display_name/location空，student_status unknown，数值与online_only null，topics=['软件','智能体']。保存代表用户提供这些信息，不联网核验身份。

## 赛事资料

- GET `/api/opportunities` → `{opportunities:[摘要...]}`。
- POST `/api/opportunities` body `{title,source_url}` → 完整资料对象，201。标题1—100字，来源为公开 HTTPS URL，不带登录凭据；相同规范URL返回已有对象，不创建重复资料。
- GET `/api/opportunities/{id}` → 完整对象。
- POST `/api/opportunities/{id}/source` body `{revision,mode:'fetch'}` 从已保存URL读取；或 `{revision,mode:'paste',text}` 导入人工摘录（最多16000字，整个JSON请求不超过64KB）。读取无模型费用。失败返回错误且保留旧快照；可刷新详情看到 last_error。不要自动重发写入。
- GET `/api/opportunities/{id}/snapshots/{snapshot_id}` → 保存的完整快照 JSON（含 raw_text 和 raw_base64）。后者可还原原始响应字节并复核 raw_sha256；UI始终按文本呈现，绝不能 innerHTML 注入原始网页。

完整对象：

```text
{id,title,source_url,revision,created_at,updated_at,last_error,
 current: null|快照,
 snapshots:[{id,created_at,origin,text_sha256,raw_sha256}],
 review:null|{id,created_at,text_sha256,source_url,official_confirmed,fields},
 review_current:boolean,
 changes:null|{text_changed:boolean,added_lines:number,removed_lines:number},
 assessment:{status,reasons:string[],unknowns:string[],as_of,profile_revision}}
```

摘要含基础字段、review_current、assessment、current_snapshot_id；不包含全文、快照列表和review。

当前快照 `{id,url,final_url,origin:'fetched'|'pasted',fetched_at,content_type,raw_sha256,text_sha256,title,text,lines:[{number,text}],candidates:[{field,label,line,quote}]}`。每个候选只是原文关键词线索，`field` 为下面五项之一；不含可信的自动填写结论。详情默认不返回 raw_text，历史快照接口返回。

第一次导入 current 非空，review null。确认同时绑定正文哈希与最终网址（review.source_url = current.final_url）。两者都相同才可沿用；任一变化后 review_current=false，旧review保留。raw哈希可以变化而正文哈希相同。详情默认也不返回 raw_base64。失败时 current 和旧记录不丢失。前端草稿与确认框也绑定最终网址，不能仅凭正文相同保留官方勾选。

## 集中确认规则

动态正文可通过同一来源写接口传 `mode:"render"`。服务器先保存公开 HTML 与同主机脚本，再在无网络的 Chromium 沙箱中渲染，快照以 `origin:"rendered"` 标识，历史快照包含原始 HTML 与脚本证据。依赖跨站资源、登录态或运行时远程接口的页面可能无法完整读取，此时可以导入摘录。公开文字型 PDF 可经 `mode:"fetch"` 获取，正文行另带从 1 开始的 `page` 页码。

POST `/api/opportunities/{id}/review` body：

```json
{"revision":2,"text_sha256":"当前正文哈希","official_confirmed":true,
 "fields":{
   "deadline":{"value":null,"line":null},
   "student_only":{"value":null,"line":null},
   "online":{"value":null,"line":null},
   "region":{"value":null,"line":null},
   "deliverables":{"value":null,"line":null}
 }}
```

- deadline：null或带时区的 ISO8601（例如 `2026-12-01T23:59:00+08:00`）。只能在用户依据原文明确确认日期、时间和时区后填写；不要把仅日期的线索自动补成23:59。
- student_only：null/true/false；true=仅限在校学生，false=该条件不限学生。online：null/true/false；true=可以线上完成参赛，false=有线下要求。
- region：null或1—80字字符串，表示明确要求的地区；没有地区限制可填 `不限`。只做规范文本相等比较，无法判定地区包含关系时显示待核验。
- deliverables：null或1—2000字字符串，汇总所需交付物。
- 非空value必须有存在的整数line，后端复制那一行原文作为 evidence。null意味着未知，不能用默认false替代。五项可以保留未知后集中保存。
- official_confirmed 表示用户已核对该来源属于主办方官方；false可保存待核验草稿，但不会成为已核验适配依据。确认框展示此范围与当前正文版本。返回最新完整资料对象。

## 初步适配

status=`needs_review|blocked|needs_info|potential_match`，显示服务端给出的中文 reasons/unknowns，不显示虚构评分或资格保证。

- 没有快照、确认未覆盖当前正文或未确认官方来源：needs_review。
- 已确认期限过期、要求学生但本人明确非学生、本人只接受线上而赛事明确需线下：blocked；仍展示其他未知项。
- 缺少规则/画像，或地区无法做明确判断：needs_info。
- 已确认的这五类条件未发现冲突且无缺项：potential_match，仅“初步可继续评估”。其他特殊资格、团队、权利与既有作品限制仍需进一步核验，不能据此自动报名或启动当前固定样本。

画像更新后每次读取重新计算适配，规则记录不被篡改。预算与时间目标目前只展示，不做没有依据的开发工时/费用预测。

## 可追溯立项草案

GET `/api/opportunities/{id}/brief` 返回 `{brief,revision}`，无草案时 `brief=null`。POST 同路径传 `{revision,objective}`，目标为 1 至 2000 字。写操作使用与规则核验相同的本地会话令牌。生成后返回增加的资料 revision。相同输入重试复用已有草案，存在冲突或陈旧写入时返回 409。

每个草案有独立 id，保存核验、来源快照和画像版本、作品目标、验收条件、原文行与未知项。材料要求未知、未确认官方来源或有明确资格冲突时不能生成。来源正文、最终网址、最新规则确认、画像或时限变化后，读取会重新检查是否仍适用。已有草案保留供核对，生成草案不会发起研发、预占费用或投稿。

草案响应的 `previous` 在首版为 `null`，后续包含同一赛事上一版的 `id`、`created_at` 与 `changes`。每个差异项提供 `field`、`before` 和 `after`，涵盖作品目标、来源网址及正文摘要、画像版本、待核实项和逐条验收条件。增删条件的一侧为 `null`。

## 前端要求

保留已有样本全部功能。资料页提供画像编辑、资料列表/创建、抓取或摘录导入、原文行号与版本、线索、五项规则编辑及依据行、官方来源确认、适配与未知项、历史快照。可用候选一键定位原文和填依据行，但不替用户选结论。错误/空/加载/版本过期/断连明确，禁重复提交，旧响应不覆盖新选择。所有外部文本按文本节点显示，链接限制 HTTPS、noopener。原文长列表按需展开，主要操作在桌面和390px窄屏可达。
