"""Turn explicit user constraints into reviewable development and demonstration steps."""

import re

__all__ = ["plan_intent"]

_MAX_SCAN = 12000
_MAX_QUOTE = 56
_CJK_RE = re.compile(r"[\u4e00-\u9fff]")
_SPLIT_RE = re.compile(r"(?:[\n。！？；;!?，]+|(?<!\d)[.,](?=\s|$))")
_ROUTE_NEG_RE = re.compile(
    r"(?:无需|不用|不要|不需|不依赖|不接入|不连|不联网|无需接入|免|模拟|本地模拟|"
    r"fake|mock|stub|without|no\s+|not\s+|never\s+|don't\s+)",
    re.I,
)
_SKIP_NEG_RE = re.compile(
    r"(?:无需|不用|不要|不做|不需|免|without\s+|no\s+need\s+for\s+|don't\s+need\s+)",
    re.I,
)
_OFFLINE_RE = re.compile(
    r"(?:纯本地|纯前端|单机|本地工具|仅离线|不联网|本地模拟|offline[- ]only|"
    r"local[- ]only|browser[- ]only|no\s+(?:backend|server|network)|"
    r"without\s+(?:backend|server))",
    re.I,
)
_INTEG_RE = re.compile(
    r"(?:微信|企微|企业微信|钉钉|飞书|支付宝|支付网关|短信|邮件服务|公众号|小程序|"
    r"第三方(?:平台|接口|服务|api)|外部(?:平台|系统|接口|服务|api)|webhook|oauth|sso|"
    r"硬件|传感器|蓝牙|串口|打印机|摄像头|nfc|gps|iot|mqtt|stripe|slack|github\s+api|"
    r"third[- ]party|external\s+(?:api|platform|service)|hardware|sensor|bluetooth|serial)",
    re.I,
)
_HTTP_RE = re.compile(
    r"(?:服务端|后端|服务器|数据库|接口|在线协同|多人实时|多用户|跨设备|多端同步|"
    r"\b(?:api|http|rest)\b|接口服务|websocket|sql(?:ite)?|postgres|mysql|redis|"
    r"server|backend|database|multi[- ]user\s+sync|shared\s+state)",
    re.I,
)
_SHARED_MUT_RE = re.compile(
    r"(?:两人.{0,8}(?:申请|领取|预约|确认)|多人|并发|互斥|抢占|审批|审核|分配|共享|协同|提交给|流转|防重|超卖|"
    r"multi[- ]user|concurrent|mutex|approv|assign|shared|collaborat|overbook|double[- ]book)",
    re.I,
)
_EXPORT_TO_RE = re.compile(r"(?:导出.{0,8}给|发给|交付给|供|export\s+(?:to|for)\s+)", re.I)
# 单用户/多用户 describe the scenario, not a separate 用户 role.
_ROLE_RE = re.compile(
    r"(?:超级管理员|系统管理员|管理员|审核员|审批人|申请人|申请者|普通用户|(?<![单多])用户|成员|员工|"
    r"客户|访客|运营|财务|主管|店长|经理|编辑|教师|老师|学生|医生|患者|商家|评委|开发者|运维|"
    r"super\s*admin|admin(?:istrator)?|reviewer|approver|applicant|member|staff|employee|"
    r"user|customer|guest|operator|finance|manager|editor|teacher|student|doctor|patient|"
    r"merchant|judge|developer|owner)",
    re.I,
)
# 编辑 can be a role (编辑可查询) or an action (查询、编辑自己的任务).
_EDIT_PREFIX = re.compile(r"(?:可以?|(?:创建|查询|流转)[、和])\s*$")
_EDIT_SUFFIX = re.compile(r"\s*(?:自己的|全部|[、和](?:创建|查询|流转))")
_KIND_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("conflict", re.compile(r"(?:只(?:能|允许|可)(?:一|1)人|互斥|并发|抢占|超卖|重复提交|防重|不得重复|先到先得|同时(?:认领|提交|预约)|mutex|concurrent|double[- ]book|overbook|exclusive)", re.I)),
    ("permission", re.compile(r"(?:权限|授权|角色|鉴权|越权|审批|审核|仅限|只允许(?:管理员|用户|员工)|禁止非|登录|隔离|只读|rbac|acl|permission|authoriz|role|auth|approv|forbid|read[- ]only|access\s+control|only\s+admin)", re.I)),
    ("privacy", re.compile(r"(?:脱敏|隐私|隐去|隐藏(?:电话|手机|姓名|邮箱)|打码|掩码|遮蔽|敏感|匿名|隐藏字段|加密|不泄露|mask|redact|anonymiz|privacy|pii|sensitive|obfuscate|hide\s+field)", re.I)),
    ("freshness", re.compile(r"(?:超过\s*\d+\s*(?:秒|分钟|小时|天)|旧数据|过期|失效|有效期|断网|重连|超时|陈旧|倒计时|同步恢复|ttl|expir|stale|offline|disconnect|reconnect|timeout|outdated|refresh|cache)", re.I)),
    ("state", re.compile(r"(?:持久化|持久|刷新不丢|重启|本地存储|保存|草稿|恢复|撤销|落盘|persist|save|reload|restart|storage|draft|resume|history|undo|durable)", re.I)),
    ("export", re.compile(r"(?:导出|下载|归档|export|download)", re.I)),
)
_POLICY_RE = {
    "conflict": re.compile(r"(?:先到先得|排队|审批|覆盖|拒绝|乐观锁|fifo|first[- ]come|reject|queue|approv|lock)", re.I),
    "privacy": re.compile(r"(?:手机|电话|身份证|邮箱|姓名|地址|银行卡|账号|密码|phone|email|id\s*card|name|address|token|secret)", re.I),
    "freshness": re.compile(r"(?:\d+\s*(?:秒|分钟|小时|天|ms|s|m|h|d|min|hour|day)|重连|覆盖|丢弃|merge|retry)", re.I),
    "integration": re.compile(r"(?:真实|沙箱|测试环境|模拟|mock|stub|real|live|sandbox)", re.I),
}
_TEMPLATES: dict[str, tuple[tuple[str, str], tuple[str, str]]] = {
    "conflict": (
        ("针对「{q}」强制互斥校验，竞争写入仅允许一条生效并拒绝冲突请求。", "开启两个并发会话对同一目标执行冲突操作，确认仅一条生效且另一条收到明确冲突提示。"),
        ("Enforce mutual exclusion for '{q}', committing one competing write and rejecting conflicting requests.", "Run two concurrent requests for the same target across separate sessions; verify one succeeds and the other gets a clear conflict error."),
    ),
    "permission": (
        ("针对「{q}」在状态变更或敏感操作前校验角色权限，拦截未授权或越权请求。", "分别使用授权与未授权角色执行对应操作，确认未授权请求被拦截且数据未变更。"),
        ("Enforce role checks for '{q}' before state changes or restricted actions, blocking unauthorized requests.", "Attempt the action with authorized and unauthorized roles; verify unauthorized attempts are rejected with no state change."),
    ),
    "privacy": (
        ("针对「{q}」在展示或导出前对敏感字段执行脱敏，避免原始明文外泄。", "检查目标界面与导出内容中的受控字段，确认仅呈现脱敏结果且不含原始明文。"),
        ("Mask or redact sensitive fields for '{q}' before display or export so raw values are not exposed.", "Inspect the rendered view and exported output for protected fields; verify only masked values appear."),
    ),
    "freshness": (
        ("针对「{q}」跟踪数据时效与连接状态，过期或断网时安全降级并提示状态。", "触发数据过期或断开网络后执行操作，确认系统给出明确状态提示并在恢复后按规则刷新。"),
        ("Track data freshness and connectivity for '{q}', degrading safely on expiry or offline state with clear status feedback.", "Simulate expiry or disconnect the network, run the flow, and verify clear status feedback plus safe recovery on reconnect."),
    ),
    "state": (
        ("针对「{q}」将关键状态与变更持久化，保证刷新或重启后准确恢复。", "完成状态变更后刷新页面或重启应用，确认变更结果完整保留且与操作前一致。"),
        ("Persist key state and mutations for '{q}' so data survives reloads or restarts.", "Apply a state change, reload or restart the app, and verify the updated state is restored intact."),
    ),
    "export": (
        ("针对「{q}」生成结构化导出文件，内容与当前视图筛选及约束保持一致。", "触发导出并打开生成文件，核对结构与记录和当前界面及约束一致。"),
        ("Generate structured exports for '{q}' matching the active view, filters, and constraints.", "Trigger the export, open the generated file, and verify its structure and records match the current view."),
    ),
    "general": (
        ("按「{q}」落实对应实体、数值与动作约束，对越界或非法输入给出明确拦截。", "分别在合法边界与越界条件下执行该操作，确认正常结果符合预期且异常输入被明确拒绝。"),
        ("Implement the entity, value, and action constraints in '{q}' with clear rejection of invalid input.", "Run the action once within bounds and once outside bounds; verify expected behavior and explicit invalid-input feedback."),
    ),
}


def _active_match(pat: re.Pattern[str], text: str, neg: re.Pattern[str]) -> re.Match[str] | None:
    for m in pat.finditer(text):
        if not neg.search(text[max(0, m.start() - 16) : m.start()]):
            return m
    return None


def _trim_quote(clause: str, span: tuple[int, int] | None = None) -> str:
    s = clause.strip()
    if len(s) <= _MAX_QUOTE:
        return s
    mid = ((span[0] + span[1]) // 2) if span else _MAX_QUOTE // 2
    start = max(0, min(mid - _MAX_QUOTE // 2, len(s) - _MAX_QUOTE))
    return s[start : start + _MAX_QUOTE].strip()


def _make_rule(kind: str, quote: str, zh: bool) -> dict[str, str]:
    beh, demo = _TEMPLATES[kind][0 if zh else 1]
    return {"quote": quote, "behavior": beh.format(q=quote), "demo": demo, "kind": kind}


def plan_intent(objective: str) -> dict:
    raw = objective[:_MAX_SCAN] if isinstance(objective, str) else ""
    zh = bool(_CJK_RE.search(raw)) or not raw.strip()
    clauses = [c.strip() for c in _SPLIT_RE.split(raw) if c.strip()]

    roles: list[str] = []
    actor_roles: set[str] = set()
    seen_roles: set[str] = set()
    for m in _ROLE_RE.finditer(raw):
        token = m.group(0).strip()
        prefix = raw[max(0, m.start() - 14) : m.start()]
        if token == "编辑" and (_EDIT_PREFIX.search(prefix) or _EDIT_SUFFIX.match(raw, m.end())):
            continue
        key = token.lower()
        if key not in seen_roles and len(roles) < 5:
            seen_roles.add(key)
            roles.append(token)
        if not _EXPORT_TO_RE.search(prefix):
            actor_roles.add(key)

    rules: list[dict[str, str]] = []
    secondary: list[tuple[str, str]] = []
    general_pool: list[str] = []
    covered_kinds: set[str] = set()
    for clause in clauses:
        hits: list[tuple[str, tuple[int, int]]] = []
        for kind, pat in _KIND_PATTERNS:
            m = _active_match(pat, clause, _SKIP_NEG_RE)
            if m:
                hits.append((kind, m.span()))
        if hits:
            k0, sp0 = hits[0]
            q0 = _trim_quote(clause, sp0)
            if len(rules) < 6:
                rules.append(_make_rule(k0, q0, zh))
                covered_kinds.add(k0)
            for k_extra, sp_extra in hits[1:]:
                secondary.append((k_extra, _trim_quote(clause, sp_extra)))
        elif len(clause) >= 2 and not _SKIP_NEG_RE.match(clause):
            general_pool.append(_trim_quote(clause))

    for k_extra, q_extra in secondary:
        if len(rules) >= 6:
            break
        if k_extra not in covered_kinds:
            rules.append(_make_rule(k_extra, q_extra, zh))
            covered_kinds.add(k_extra)

    if not rules:
        for q in general_pool[:3]:
            rules.append(_make_rule("general", q, zh))
            covered_kinds.add("general")

    has_integ = any(_active_match(_INTEG_RE, c, _ROUTE_NEG_RE) for c in clauses)
    offline_only = bool(_OFFLINE_RE.search(raw))
    has_http = any(_active_match(_HTTP_RE, c, _ROUTE_NEG_RE) for c in clauses)
    has_shared = any(_active_match(_SHARED_MUT_RE, c, _ROUTE_NEG_RE) for c in clauses)
    multi_mut = has_shared or "conflict" in covered_kinds or (len(actor_roles) >= 2 and "permission" in covered_kinds)

    if has_integ and not offline_only:
        route = "integration"
        reason = "明确依赖外部平台、第三方服务或真实硬件交互。" if zh else "Explicitly depends on an external platform, third-party service, or real hardware."
    elif not offline_only and (has_http or multi_mut):
        route = "http"
        reason = "涉及服务端/数据库或多角色共享状态变更，优先采用 HTTP 服务架构。" if zh else "Requires server/database persistence or multi-role shared state mutations; prefer an HTTP service."
    else:
        route = "offline"
        reason = "优先采用离线原型。若需跨设备共享，请在构想中明确服务端需求。" if zh else "Prefer an offline prototype. Specify any shared backend or external integrations."

    questions: list[str] = []
    if not clauses:
        questions.append("请补充核心功能目标与最关键的业务约束。" if zh else "What is the core goal and most important constraint?")
    else:
        if route == "integration" and not _POLICY_RE["integration"].search(raw):
            questions.append("评审时外部平台或硬件是否允许使用本地模拟替代真实凭证？" if zh else "Can the external platform or hardware be mocked locally during judging?")
        if "conflict" in covered_kinds and not _POLICY_RE["conflict"].search(raw):
            questions.append("并发冲突时应按先到先得直接拒绝，还是进入排队/审批？" if zh else "On concurrent conflict, should later requests be rejected first-come-first-served or queued?")
        if "privacy" in covered_kinds and not _POLICY_RE["privacy"].search(raw):
            questions.append("需要明确哪些具体字段在展示或导出时必须脱敏？" if zh else "Which exact fields must be masked on display or export?")
        if "freshness" in covered_kinds and not _POLICY_RE["freshness"].search(raw):
            questions.append("数据过期阈值以及断网重连后的冲突处理策略是什么？" if zh else "What is the expiry threshold and reconnect sync policy?")

    return {
        "route": route,
        "reason": reason,
        "roles": roles[:5],
        "rules": rules[:6],
        "questions": questions[:2],
    }
