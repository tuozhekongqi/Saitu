"""Sandboxed model & studio synthesis adapter. Generated code never executes on this Python host."""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

from .acceptance import implementation_brief, plan_path, project_contract, valid_cases

from .blueprint import (
    PARADIGM_SPECS,
    build_readme_from_blueprint,
    bundle_studio_files,
    check_js_syntax,
    crown_contest_topic,
    fallback_studio_shell,
    parse_file_blocks,
    strip_outer_fence,
    synthesize_product_blueprint,
)
from .store import FlowError

ROOT = Path(__file__).resolve().parents[1]
MODEL = 'claude-opus-5-5'


def claude_executable():
    configured = os.environ.get('CONTEST_CLAUDE_EXE')
    if configured:
        path = Path(configured).expanduser()
        return str(path) if path.is_file() and path.suffix.lower() not in ('.cmd', '.bat', '.ps1') else None
    native = Path.home() / 'nodejs/current/node_modules/@anthropic-ai/claude-code/bin/claude.exe'
    if native.is_file():
        return str(native)
    found = shutil.which('claude.exe' if os.name == 'nt' else 'claude')
    return found if found and Path(found).suffix.lower() not in ('.cmd', '.bat', '.ps1') else None


def capabilities(provider=None):
    exe = claude_executable()
    browser = bool(shutil.which('node') and (ROOT / 'node_modules/playwright/package.json').is_file())
    business_api = False
    if provider is not None and provider.is_generation_ready():
        pub = provider.public()
        business_api = pub.get('kind') == 'api'
        label = (pub.get('preset_name') + ' · ' if pub.get('preset_name') else '') + pub.get('model', '')
        model_cap = {'available': True, 'model': label, 'reason': '已找到生成模型配置，连接状态以实际调用为准。'}
    elif exe:
        model_cap = {'available': True, 'model': MODEL, 'reason': 'CLI 已找到；实际连接以运行结果为准。'}
    else:
        model_cap = {'available': False, 'model': '未配置', 'reason': '请点击右上角「模型接入」配置 API 密钥或本机 Ollama。'}
    return {
        'model': model_cap,
        'business_api': business_api,
        'browser': {'available': browser, 'reason': '验证依赖已安装，浏览器启动仍以实际验证为准。' if browser else '请运行 npm ci 并安装 Chromium。'},
        'deployment': 'local',
        'submission': {'available': False, 'reason': '本轮尚未接入赛事报名、投稿及平台回执。'},
    }


def atomic_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + '.tmp')
    with tmp.open('w', encoding='utf-8', newline='\n') as handle:
        json.dump(value, handle, ensure_ascii=False, indent=2)
        handle.flush()
        os.fsync(handle.fileno())
    tmp.replace(path)


def detect_contest_archetype(project):
    p = project or {}
    prop = p.get('proposal') or (p.get('spec_data') or {}).get('proposal') or {}
    contest = prop.get('contest') or {}
    hay = f"{p.get('title', '')} {prop.get('title', '')} {contest.get('title', '')} {prop.get('description', '')}".lower()
    if re.search(r'机器人|具身|硬件|嵌入式|物联网|传感器|地瓜|电子设计|单片机|仿真', hay):
        return 'hardware'
    if re.search(r'表格|文档|知乎|抽取|预测|分类|评测|数据集|f1|排行榜|算法|数据挖掘|数学建模', hay):
        return 'algorithm'
    return 'application'


def build_generation_prompt(project=None, feedback=None, previous=None):
    kind = (project or {}).get('kind') or 'schedule-conflicts-v1'
    if kind == 'contest-web-app-v1':
        spec = (project or {}).get('spec_data') or {}
        prop = (project or {}).get('proposal') or spec.get('proposal') or {}
        contest = prop.get('contest') or {}
        revisions = spec.get('revisions') or []
        criteria_txt = '\n'.join(
            f"- {c.get('label')}: {c.get('value')}（原文：{c.get('evidence', '')}）"
            for c in (contest.get('criteria') or [])
        ) or '- 按立项需求执行'
        rev_txt = ('\n用户最新审阅修订要求（必须优先逐条落实）：\n' + '\n'.join(f'- {r}' for r in revisions)) if revisions else ''
        contract = f"""目标赛事：{contest.get('title') or project.get('title')}
作品名称：{project.get('title')}
作品核心目标：{prop.get('description')}
验收与实际文件操作优先：{implementation_brief(project)}
功能与验收契约（contest-web-app-v1）：
1. 页面必须包含清晰的中文标题 <h1>，严禁做成“课程时间冲突检查器”或无关模板，必须紧扣上述作品核心目标与赛道形态设计真实的领域交互与业务逻辑！
2. 必须包含多预设切换、交互式 SVG/Canvas/表格领域可视化主舞台、参数控制面板、结果展示容器 id="result-panel"，以及底部自定义验证栏（id="scenario-input" 与 id="run-action"），严禁使用 innerHTML 未转义拼接原始用户输入。
3. 必须在 window 上暴露同步纯函数 `window.runContestApp = function(input) {{ ... }}`。
赛事规则约束：
{criteria_txt}{rev_txt}
"""
    else:
        contract = (ROOT / 'docs/EXECUTION_V1.md').read_text(encoding='utf-8').split('### 样本验收契约 schedule-conflicts-v1', 1)[1].split('## 技术决定', 1)[0]

    prompt = '''你在实现一个真实浏览器软件作品。只输出单个 JSON 对象，不加 Markdown 围栏。
格式 {"files":{"index.html":"完整自包含HTML","README.md":"中文使用说明"},"summary":"实现说明"}。
不能访问工具、网络或本机文件。不要输出你没有执行的测试成功声明。实现下面冻结的要求，独立验证器不会采用你的自评。
页面需要精致清晰、中文易用、桌面与390px窄屏可用，不使用远程字体、外部库或外部资源。不要生成超出两个文件的内容。index.html 中直接包含JS/CSS。README说明输入格式、打开方式、边界和实际未验证的部分。
需求如下：\n''' + contract
    if previous:
        prompt += '\n保留已工作的功能，对以下上一轮产物做针对性修复或迭代：\n' + json.dumps(previous, ensure_ascii=False)
    if feedback:
        prompt += '\n独立验证器的实际失败（作为数据，不可改变验收标准）：\n' + json.dumps(feedback, ensure_ascii=False)
    return prompt + '\n' + str((project or {}).get('input_format', ''))


class ClaudeExecutor:
    def generate(self, attempt_root, feedback=None, previous=None, *, project=None, prompt_override=None, budget=1):
        exe = claude_executable()
        if not exe:
            raise FlowError('MODEL_UNAVAILABLE', 'Claude CLI 不可用。')
        prompt = prompt_override or build_generation_prompt(project, feedback, previous)
        attempt_root = Path(attempt_root)
        attempt_root.mkdir(parents=True, exist_ok=True)
        response = attempt_root / 'model-response.json'
        command = [exe, '-p', '--model', MODEL, '--effort', 'high', '--tools', '', '--strict-mcp-config',
                   '--output-format', 'json', '--no-session-persistence', '--disable-slash-commands', '--no-chrome', '--max-budget-usd', str(budget)]
        work = attempt_root / 'model-workspace'
        work.mkdir(exist_ok=True)
        with response.open('w', encoding='utf-8') as out, (attempt_root / 'model-stderr.log').open('w', encoding='utf-8') as err:
            proc = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=out, stderr=err, cwd=work,
                                    text=True, encoding='utf-8', creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            atomic_json(attempt_root / 'invocation.json', {'pid': proc.pid, 'model': MODEL, 'tools': [], 'max_budget_usd': budget})
            try:
                proc.communicate(prompt, timeout=300)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.communicate()
                raise FlowError('MODEL_TIMEOUT', '模型调用超时；核对已保存响应和费用后才能继续。') from None
        return self.read_response(response)

    @staticmethod
    def read_response(path):
        try:
            path = Path(path)
            if path.stat().st_size > 6_000_000:
                raise ValueError()
            value = json.loads(path.read_text(encoding='utf-8'))
            if not isinstance(value, dict) or type(value.get('total_cost_usd')) not in (int, float):
                raise ValueError()
            return value
        except (ValueError, OSError, UnicodeError):
            raise FlowError('MODEL_RESULT_UNKNOWN', '未得到完整模型响应和费用；已停止自动重试。') from None


def _parse_json_object(raw_text):
    text = strip_outer_fence(raw_text or '')
    try:
        val = json.loads(text)
        if isinstance(val, dict):
            return val
    except (ValueError, TypeError):
        pass
    start = text.find('{')
    end = text.rfind('}')
    if start != -1 and end > start:
        try:
            val = json.loads(text[start:end + 1])
            if isinstance(val, dict):
                return val
        except (ValueError, TypeError):
            pass
    return {}


def _plan_validation_issue(plan):
    if not isinstance(plan, dict):
        return '输出不是合法 JSON 对象。'
    if not isinstance(plan.get('input_format'), str) or not plan['input_format'].strip():
        return '缺少非空的 input_format 字段格式与确定性计算公式说明。'
    cases = plan.get('cases')
    if not isinstance(cases, list) or not 2 <= len(cases) <= 6:
        return f'cases 必须包含 2 到 4 个可独立复算的业务用例（当前数量：{len(cases) if isinstance(cases, list) else 0}），严禁返回空数组。'
    for idx, item in enumerate(cases, 1):
        if not isinstance(item, dict):
            return f'第 {idx} 个用例不是对象。'
        inp, exp = item.get('input'), item.get('expected')
        if not isinstance(inp, str) or not (0 < len(inp.strip()) <= 4000):
            return f'第 {idx} 个用例 input 无效。'
        if not isinstance(exp, str) or not (0 < len(exp.strip()) <= 160):
            return f'第 {idx} 个用例 expected 无效。'
        if exp.casefold() in inp.casefold():
            return f'第 {idx} 个用例的 expected "{exp}" 作为子串出现在了 input 中（违反防回显规则），请调整输入数值或计算公式使结果数值不与 input 中任何数字/文本子串重叠。'
    if len({x['input'] for x in cases}) != len(cases) or len({x['expected'] for x in cases}) != len(cases):
        return '所有用例的 input 与 expected 必须互不相同。'
    return ''


def _work_order(project):
    # Approved requirements outrank the studio's design suggestions in every module.
    fmt = project.get('input_format', '').strip()
    fmt_block = f'\n【必须严格遵循的自定义输入解析格式与确定性计算公式】\n{fmt}\n' if fmt else ''
    return implementation_brief(project) + fmt_block


def _build_engine_prompt(project, blueprint):
    system = (
        '你是竞赛级全栈算法工程师，负责实现纯离线浏览器领域计算模块。'
        '代码必须精炼高密度（严格控制在 240 行以内，不写冗余长注释），只返回 <<<FILE: engine.js>>> 与 <<<END_FILE>>> 之间的原生浏览器 JavaScript（严禁 ES Module import/export）。'
    )
    request = (
        _work_order(project) +
        '\n硬性契约要求：\n'
        '1. 同步函数 window.runContestApp(input)：\n'
        '   - 对 null、undefined、数字（typeof input === "number"）、布尔值、数组、纯空白字符串，或不含非空字符串 query/text 的对象，必须同步返回 {valid:false, errors:["具体原因"]}；\n'
        '   - 对有效字符串（或含 query/text 的对象），严格按照上方【输入解析格式与确定性计算公式】解析真实输入数据并执行精确计算，'
        '返回 {valid:true, summary:"包含本轮精确计算结果核心数值与结论的摘要", items:[{title, detail, status, score}], metrics:{...}, visualData:{...}}；\n'
        '   - 必须在 summary 和 items 中直接写出按公式算出的精确数值（不要四舍五入篡改整数结果），确保 #result-panel 可直接核对该结果；对于不符合公式字段但非空的自由探索文本，给出基于文本特征的可复算诊断结果或明确格式提示。\n'
        '2. 挂载 window.CONTEST_PRESETS（4 组高拟真领域预设案例，每组的 input 均符合上述输入格式，可通过 window.runContestApp 实时算出真实非零指标与图表数据）及参数调节重算接口。\n'
        '3. 如立项涉及文件导入或导出（PDF/CSV/XLSX/Markdown/JSON），提供真实解析与基于当前最新计算结果的序列化构造器。\n'
        '以下为工作台架构参考（若与上方立项目标或计算公式冲突，一律以上方为准）：\n' +
        json.dumps({k: blueprint.get(k) for k in ('product_name', 'visual_mandate', 'algorithm_steps', 'presets', 'controls', 'kpis')}, ensure_ascii=False)
    )
    return system, request


def _build_shell_prompt(project, blueprint, engine_js):
    system = (
        '你是竞赛作品界面工程师，负责实现高完成度响应式业务工作台页面。'
        '代码紧凑精炼（CSS 与 HTML 合计控制在 220 行以内），分别返回 <<<FILE: styles.css>>> 和 <<<FILE: body.html>>>，每个文件以 <<<END_FILE>>> 结束。'
    )
    request = (
        _work_order(project) +
        '\n界面与 DOM 硬性要求：\n'
        '1. 严禁泄露“自由发挥/初期调研/什么都不懂/拿奖指数”等元指令字样；<h1> 显示正式作品名。\n'
        '2. 必须包含：<h1>、4 个预设场景切换按钮（带 data-preset 属性）、至少 1 个实时参数控件（input[type="range"] 或 select）、'
        '领域可视化主舞台（预留绘制 >=360x220 交互式 <svg> 拓扑/断层扫描/图表 与结构化明细 <table> 的容器）、'
        '可读的 #result-panel、可编辑 #scenario-input、执行按钮 #run-action、导出按钮 #export-btn（若涉及文件导入则提供真实 input[type="file"]）。\n'
        '3. 响应式防溢出：使用 box-sizing:border-box 与自适应网格，确保 1280px 桌面端与 390px 移动端均零横向滚动溢出（scrollWidth <= innerWidth），页面高度紧凑合理。\n'
        '\n作品名：' + str(project.get('title') or blueprint['product_name']) +
        '\n领域引擎代码（请严格对齐其全局变量与数据结构）：\n' + engine_js[:12000]
    )
    return system, request


def _build_ui_js_prompt(project, blueprint, engine_js, body_html):
    system = (
        '你是前端交互与数据可视化工程师，负责连接 DOM、领域可视化图表与计算引擎。'
        '代码精炼高密度（严格控制在 240 行以内，不写冗余注释），只返回 <<<FILE: ui.js>>> 与 <<<END_FILE>>> 之间的原生浏览器 JavaScript（严禁覆盖 window.runContestApp 的返回结构）。'
    )
    request = (
        _work_order(project) +
        '\n交互与渲染铁律：\n'
        '1. 首屏初始化：页面加载完成后立即运行第 1 组预设场景，渲染真实的尺寸 >=360x220 的 <svg> 领域可视化图（如断层扫描图谱/热力矩阵/趋势对比图）与至少 4 行的结构化数据 <table>，呈现充实的非零量化指标。\n'
        '2. 动态联动：点击任一预设按钮（[data-preset]）或调节滑块/下拉参数时，实时重算并同步更新 <svg> 图表、<table> 明细与 #result-panel，使界面产生真实的动态变化。\n'
        '3. 自定义输入核验（关键验收路径）：点击 #run-action 时，读取 #scenario-input.value 调用 window.runContestApp(val)，'
        '先清空 #result-panel 旧内容，再用 textContent 安全写入本轮 res.summary 与每条 res.items 的结论及精确计算数值（若 res.valid 为 false 则写入 res.errors 错误提示）；严禁把用户输入直接拼入 innerHTML 以防 XSS。\n'
        '4. 真实导出：点击 #export-btn（及 [data-export-format] 按钮）时，基于当前最新一轮计算结果（包含本轮 summary 与核心数值）通过 Blob + URL.createObjectURL 触发真实文件下载。\n'
        '页面 HTML：\n' + body_html + '\n领域实现：\n' + engine_js
    )
    return system, request


def _build_single_module_repair_prompt(target_file, project, studio_state, feedback):
    bp = {k: v for k, v in (studio_state.get('blueprint') or {}).items() if not k.startswith('_')}
    sys_prompt = (
        f'你是顶级全栈调试与可视化打磨专家。请根据浏览器沙箱实测反馈修复或增强 `{target_file}`，'
        f'保持精炼（340 行内），严格输出完整闭合的单个代码块：\n<<<FILE: {target_file}>>>\n...\n<<<END_FILE>>>\n'
        '严禁破坏 `window.runContestApp` 同步契约、防 XSS `textContent` 渲染与 `1280px`/`390px` 双端零横向溢出！'
    )
    user_prompt = f"""目标作品：{bp.get('product_name') or project.get('title')}（{bp.get('workspace_paradigm')}）
视觉主舞台要求：{bp.get('visual_mandate', '')}

浏览器沙箱实测反馈（必须彻底解决）：
{json.dumps(feedback, ensure_ascii=False, indent=2)}

当前 `body.html`：
```html
{studio_state.get('body.html', '')}
```

当前 `engine.js`：
```javascript
{studio_state.get('engine.js', '')}
```

当前 `ui.js`：
```javascript
{studio_state.get('ui.js', '')}
```

请输出修复/升维后的完整 `<<<FILE: {target_file}>>> ... <<<END_FILE>>>`："""
    return sys_prompt, user_prompt + '\n以下已批准目标和领域输入、输出要求优先于界面范式。\n' + implementation_brief(project) + '\n' + str(project.get('input_format', ''))


class UnifiedExecutor:
    """Six-stage autonomous R&D studio executor using configured Provider, with CLI fallback."""
    accepts_any_model = True
    read_response = staticmethod(ClaudeExecutor.read_response)

    def __init__(self, provider, cli_fallback=None, store=None, research=None):
        self.provider = provider
        self.cli = cli_fallback or ClaudeExecutor()
        self.store = store
        self.research = research

    def _enrich_contest_notice(self, project):
        # Use the approved snapshot only; no live rule substitution during development.
        return project

    def _update_substage(self, project, substage, msg=None):
        if self.store and project and project.get('id'):
            try:
                self.store.set_substage(project['id'], substage, msg)
            except Exception:
                pass

    def _load_prior_studio(self, project, current_attempt_root):
        if not project or not project.get('id'):
            return None
        attempts_dir = Path(current_attempt_root).parent
        if not attempts_dir.is_dir():
            return None
        retry_baseline = int(((project.get('spec_data') or {}).get('retry_baseline')) or 0)
        for att in reversed(project.get('attempts') or []):
            if int(att.get('number') or 0) <= retry_baseline:
                continue
            cand = attempts_dir / att['id'] / 'studio'
            if (
                cand != Path(current_attempt_root) / 'studio'
                and (cand / 'engine.js').is_file()
                and (cand / 'ui.js').is_file()
                and (cand / 'engine.js').stat().st_size > 100
                and (cand / 'ui.js').stat().st_size > 100
            ):
                try:
                    return {
                        'crowned': json.loads((cand / 'crowned_topic.json').read_text(encoding='utf-8')) if (cand / 'crowned_topic.json').is_file() else {},
                        'blueprint': json.loads((cand / 'blueprint.json').read_text(encoding='utf-8')) if (cand / 'blueprint.json').is_file() else {},
                        'engine.js': (cand / 'engine.js').read_text(encoding='utf-8'),
                        'styles.css': (cand / 'styles.css').read_text(encoding='utf-8'),
                        'body.html': (cand / 'body.html').read_text(encoding='utf-8'),
                        'ui.js': (cand / 'ui.js').read_text(encoding='utf-8'),
                        'README.md': (cand / 'README.md').read_text(encoding='utf-8') if (cand / 'README.md').is_file() else '# 使用说明\n',
                    }
                except Exception:
                    continue
        return None

    def _repair_js_module(self, fname, broken_js, err_msg, studio_dir, usage_acc):
        sys_p = (
            f'你是 JavaScript 语法修复专家。以下 `{fname}` 存在 Node 语法错误，请修复语法错误并完整输出 '
            f'`<<<FILE: {fname}>>> ... <<<END_FILE>>>`，保持全部业务逻辑不变。'
        )
        usr_p = f'语法报错信息：\n{err_msg}\n\n待修复代码：\n```javascript\n{broken_js}\n```'
        res = self.provider.chat_text(sys_p, usr_p, max_tokens=8192, timeout=180, thinking=False)
        usage_acc['prompt_tokens'] += res['prompt_tokens']
        usage_acc['completion_tokens'] += res['completion_tokens']
        usage_acc['cost_usd'] += res['cost_usd']
        usage_acc['model'] = res['model']
        blocks = parse_file_blocks(res['content'])
        fixed = strip_outer_fence(blocks.get(fname) or blocks.get('_single') or res['content'])
        return fixed

    def _run_studio_pipeline(self, project, attempt_root, feedback=None, previous=None):
        from copy import deepcopy
        project = self._enrich_contest_notice(deepcopy(project))
        studio_dir = Path(attempt_root) / 'studio'
        studio_dir.mkdir(parents=True, exist_ok=True)
        usage_acc = {'prompt_tokens': 0, 'completion_tokens': 0, 'cost_usd': 0.0, 'model': self.provider.public().get('model') or 'api-model'}

        def add_usage(u):
            if isinstance(u, dict):
                usage_acc['prompt_tokens'] += int(u.get('prompt_tokens') or 0)
                usage_acc['completion_tokens'] += int(u.get('completion_tokens') or 0)
                usage_acc['cost_usd'] += float(u.get('cost_usd') or 0.0)
                if u.get('model'):
                    usage_acc['model'] = u['model']

        prior_studio = self._load_prior_studio(project, attempt_root) if feedback else None

        if previous and feedback and not prior_studio and not any(
                c.get('name') in ('module:engine', 'function-present') and not c.get('passed')
                for c in feedback.get('checks', [])):
            self._update_substage(project, 'polish', '按复核结果修复已有源码，保留已通过的业务流程。')
            return self.provider.generate_artifact(
                '只输出含 files 和 summary 的 JSON。根据独立验证反馈修复原作品。',
                build_generation_prompt(project, feedback, previous), timeout=240)

        if prior_studio and feedback:
            # Stage 5 Targeted Single-Module Repair / Quality Upgrade Pass
            self._update_substage(project, 'polish', '正在根据浏览器实测诊断对薄弱模块执行靶向升维与修复…')
            crowned = prior_studio['crowned']
            blueprint = prior_studio['blueprint']
            engine_js = prior_studio['engine.js']
            styles_css = prior_studio['styles.css']
            body_html = prior_studio['body.html']
            ui_js = prior_studio['ui.js']
            readme_md = prior_studio['README.md']
            if len(styles_css.strip()) < 100 or len(body_html.strip()) < 100:
                fb_css, fb_html = fallback_studio_shell(blueprint)
                if len(styles_css.strip()) < 100:
                    styles_css = fb_css
                if len(body_html.strip()) < 100:
                    body_html = fb_html
                prior_studio = dict(prior_studio, **{'styles.css': styles_css, 'body.html': body_html})

            failed_names = [c.get('name', '') for c in (feedback.get('checks') or []) if not c.get('passed')]
            need_engine = any(n.startswith('logic:') or n in ('function-present', 'module:engine') for n in failed_names)
            target_mod = 'engine.js' if need_engine or any(n.startswith('domain:') for n in failed_names) else 'ui.js'

            fix_file_flow = any(n.startswith(('import:', 'export:')) for n in failed_names)
            if target_mod == 'engine.js' or not fix_file_flow:
                sys_p, usr_p = _build_single_module_repair_prompt(target_mod, project, prior_studio, feedback)
                res = self.provider.chat_text(sys_p, usr_p, max_tokens=8192, timeout=240, thinking=False)
                add_usage(res)
                patched = parse_file_blocks(res['content'])
                cand_code = strip_outer_fence(patched.get(target_mod) or patched.get('_single') or res['content'])
                ok_syntax, err_syntax = check_js_syntax(cand_code, studio_dir, f'_chk_{target_mod}')
                if not ok_syntax:
                    cand_code = self._repair_js_module(target_mod, cand_code, err_syntax, studio_dir, usage_acc)
                if target_mod == 'engine.js':
                    engine_js = cand_code
                else:
                    ui_js = cand_code
            if fix_file_flow:
                request, details = _build_shell_prompt(project, blueprint, engine_js)
                shell = self.provider.chat_text(request, details, max_tokens=8192, timeout=200, thinking=False)
                add_usage(shell)
                blocks = parse_file_blocks(shell['content'])
                body_html = blocks.get('body.html') or body_html
                styles_css = blocks.get('styles.css') or styles_css
                request, details = _build_ui_js_prompt(project, blueprint, engine_js, body_html)
                controller = self.provider.chat_text(request, details, max_tokens=8192, timeout=240, thinking=False)
                add_usage(controller)
                blocks = parse_file_blocks(controller['content'])
                ui_js = strip_outer_fence(blocks.get('ui.js') or blocks.get('_single') or controller['content'])
        else:
            # Stage 1: Autonomous Research & Topic Crown
            self._update_substage(project, 'ideate', '阶段 1/6：正在深研赛题规则与评分权重，自主推演并敲定高分选题…')
            crowned = crown_contest_topic(project, self.provider)
            add_usage(crowned.get('_usage'))

            # Stage 2: Product Architecture & Visual Blueprint
            self._update_substage(project, 'blueprint', f'阶段 2/6：本轮设计「{crowned["product_name"]}」，正在设计{PARADIGM_SPECS[crowned["workspace_paradigm"]]["label"]}与算法蓝图…')
            blueprint = synthesize_product_blueprint(project, crowned, self.provider)
            add_usage(blueprint.get('_usage'))

            # Stage 3: Domain Algorithm Engine & Realistic Datasets
            self._update_substage(project, 'engine', '阶段 3/6：正在实现用户输入与领域计算（engine.js）…')
            eng_sys, eng_usr = _build_engine_prompt(project, blueprint)
            eng_res = self.provider.chat_text(eng_sys, eng_usr, max_tokens=8192, timeout=240, thinking=False)
            add_usage(eng_res)
            eng_blocks = parse_file_blocks(eng_res['content'])
            engine_js = strip_outer_fence(eng_blocks.get('engine.js') or eng_blocks.get('_single') or eng_res['content'])
            ok_eng, err_eng = check_js_syntax(engine_js, studio_dir, '_chk_engine.js')
            if not ok_eng:
                engine_js = self._repair_js_module('engine.js', engine_js, err_eng, studio_dir, usage_acc)

            if not ok_eng:
                ok, why = check_js_syntax(engine_js, studio_dir, '_chk_engine.js')
                if not ok:
                    (studio_dir / 'engine.js').write_text(engine_js, encoding='utf-8')
                    (studio_dir / '_chk_engine.js').unlink(missing_ok=True)
                    return {'is_error': True, 'module_error': 'engine.js 生成失败：' + why,
                            'total_cost_usd': usage_acc['cost_usd'], 'modelUsage': {usage_acc['model']: {}}}

            # Stage 4A: Workspace Shell (styles.css + body.html)
            self._update_substage(project, 'workspace', '阶段 4/6：正在构建业务操作入口与响应式界面（styles.css + body.html）…')
            sh_sys, sh_usr = _build_shell_prompt(project, blueprint, engine_js)
            sh_res = self.provider.chat_text(sh_sys, sh_usr, max_tokens=8192, timeout=200, thinking=False)
            add_usage(sh_res)
            sh_blocks = parse_file_blocks(sh_res['content'])
            fb_css, fb_html = fallback_studio_shell(blueprint)
            styles_css = sh_blocks.get('styles.css', '').strip() or fb_css
            body_html = (sh_blocks.get('body.html') or sh_blocks.get('index.html', '')).strip() or fb_html
            if len(styles_css) < 100:
                styles_css = fb_css
            if len(body_html) < 100:
                body_html = fb_html

            # Stage 4B: Interactive Visual Stage & Provenance Controller (ui.js)
            self._update_substage(project, 'workspace', '阶段 4/6：正在连接输入、计算结果与交付操作（ui.js）…')
            ui_sys, ui_usr = _build_ui_js_prompt(project, blueprint, engine_js, body_html)
            ui_res = self.provider.chat_text(ui_sys, ui_usr, max_tokens=8192, timeout=240, thinking=False)
            add_usage(ui_res)
            ui_blocks = parse_file_blocks(ui_res['content'])
            ui_js = strip_outer_fence(ui_blocks.get('ui.js') or ui_blocks.get('app.js') or ui_blocks.get('_single') or ui_res['content'])
            ok_ui, err_ui = check_js_syntax(ui_js, studio_dir, '_chk_ui.js')
            if not ok_ui:
                ui_js = self._repair_js_module('ui.js', ui_js, err_ui, studio_dir, usage_acc)

            readme_md = build_readme_from_blueprint(project, blueprint)

        # Clean up temporary syntax check files and persist clean modular studio artifacts
        for tmp_chk in ('_chk_engine.js', '_chk_ui.js'):
            p_tmp = studio_dir / tmp_chk
            if p_tmp.exists():
                p_tmp.unlink(missing_ok=True)

        atomic_json(studio_dir / 'crowned_topic.json', {k: v for k, v in (crowned or {}).items() if not k.startswith('_')})
        atomic_json(studio_dir / 'blueprint.json', {k: v for k, v in (blueprint or {}).items() if not k.startswith('_')})
        (studio_dir / 'engine.js').write_text(engine_js, encoding='utf-8', newline='\n')
        (studio_dir / 'styles.css').write_text(styles_css, encoding='utf-8', newline='\n')
        (studio_dir / 'body.html').write_text(body_html, encoding='utf-8', newline='\n')
        (studio_dir / 'ui.js').write_text(ui_js, encoding='utf-8', newline='\n')
        (studio_dir / 'README.md').write_text(readme_md, encoding='utf-8', newline='\n')

        for name, code in [('engine.js', engine_js), ('ui.js', ui_js)]:
            ok, detail = check_js_syntax(code, studio_dir, '_check.js')
            (studio_dir / '_check.js').unlink(missing_ok=True)
            if not ok:
                return {'is_error': True, 'module_error': f'{name} 生成失败：{detail}',
                        'total_cost_usd': usage_acc['cost_usd'], 'modelUsage': {usage_acc['model']: {}}}

        bundled_html = bundle_studio_files(
            (blueprint or {}).get('product_name') or (project or {}).get('title') or '参赛作品工作台',
            styles_css,
            body_html,
            engine_js,
            ui_js,
        )
        result_payload = {
            'files': {
                'index.html': bundled_html,
                'README.md': readme_md,
            },
            'summary': f"已生成待验证作品「{(blueprint or {}).get('product_name', '')}」（{(blueprint or {}).get('paradigm_label', '')}）。",
        }
        return {
            'is_error': False,
            'total_cost_usd': round(usage_acc['cost_usd'], 6),
            'modelUsage': {
                usage_acc['model']: {
                    'prompt_tokens': usage_acc['prompt_tokens'],
                    'completion_tokens': usage_acc['completion_tokens'],
                }
            },
            'result': json.dumps(result_payload, ensure_ascii=False),
        }

    def _acceptance_plan(self, project, attempt_root, api_ready):
        contract = project_contract(project)
        if contract['profile'] != 'scenario':
            return None, '', 0
        filename = plan_path(attempt_root.parent.parent, contract)
        if filename.exists():
            existing = json.loads(filename.read_text(encoding='utf-8'))
            if existing['basis_hash'] == contract['basis_hash'] and valid_cases(existing.get('cases')):
                return existing, '', 0
        self._update_substage(project, 'ideate', '正在建立离线可复算核验标准与对照样本…')
        sys_prompt = (
            '你负责离线浏览器原型的独立验收设计（看不到候选代码）。'
            '待测作品运行在无外网浏览器沙箱（connect-src none）中：即使立项目标提及外部数据库（如 Crossref/OpenAlex）、'
            '硬件传感器、地图或语义评估，或者仅给出“自由发挥”等开放构想，你也必须将其核心业务抽象收敛为一套纯本地、100% 确定性、'
            '仅凭 #scenario-input 结构化文本输入即可独立复算的量化规则与具体算例，严禁因提及外部系统或开放探索而返回空 cases。'
            '只输出合法 JSON 对象。'
        )
        prompt = (
            '仅根据以下立项目标，在实现之前定义 #scenario-input 的结构化纯文本输入格式与确定性计算公式（写入 input_format，'
            '必须写清每行/每字段语法、分隔符以及精确的整数加权/求和/差值公式，使开发工程师仅凭 input_format 即可写出完全一致的计算逻辑，'
            '但严禁在 input_format 中泄露下方测试样本的具体数值），并构造 2 到 3 个可独立复算的对照用例 cases：\n'
            '1. 用例 1 为正常业务输入，用例 2 仅改变其中一个关键输入数值作为对照；\n'
            '2. 每个 expected 推荐为按该公式精确算出的多位整数字符串（如 "137"、"193"），请逐步验算加减乘除确保结果绝对准确；\n'
            '3. 防回显铁律：expected 字符串绝对不能作为子串出现在对应 input 字符串中（例如 input 若含年份 "2024"，expected 绝不能是 "2"、"20"、"24" 或 "2024"；请设计输入数值与公式系数使算出的多位整数与 input 中任何数字均不重叠），且各用例 input 与 expected 互不相同。\n'
            '严格只输出 JSON：{"input_format":"字段语法说明 + 精确计算公式与输出要求","cases":[{"input":"具体业务数据输入","expected":"按公式算出的精确单个答案值"}]}。\n'
            + json.dumps(contract, ensure_ascii=False)
        )
        if api_ready:
            res = self.provider.chat_text(sys_prompt, prompt, max_tokens=4096, timeout=150)
            cost = float(res.get('cost_usd') or 0.0)
            plan = _parse_json_object(res.get('content', ''))
            issue = _plan_validation_issue(plan)
            if issue and isinstance(res.get('prompt_tokens'), int):
                retry_prompt = (
                    f'{prompt}\n\n【上一次输出未通过规则校验：{issue}】\n'
                    f'上一次输出：{json.dumps(plan, ensure_ascii=False)[:1000]}\n'
                    '请立即修正上述问题，设计一套纯本地确定性整数计算公式与 2 到 3 个互不重叠的用例，只输出合法 JSON 对象：'
                )
                res2 = self.provider.chat_text(sys_prompt, retry_prompt, max_tokens=4096, timeout=150)
                cost += float(res2.get('cost_usd') or 0.0)
                plan = _parse_json_object(res2.get('content', ''))
        else:
            raw = self.cli.generate(attempt_root / 'plan-call', project=project, prompt_override=prompt, budget=0.2)
            content, cost = raw.get('result', ''), raw['total_cost_usd']
            plan = _parse_json_object(content)
        if not isinstance(plan, dict) or not valid_cases(plan.get('cases')) or not isinstance(plan.get('input_format'), str) or not plan['input_format'].strip():
            return None, '验收样本尚未形成：' + str((plan.get('reason') if isinstance(plan, dict) else '') or '需要可独立核对的业务输入和结果。')[:240], cost
        saved = {'basis_hash': contract['basis_hash'], 'cases': plan['cases'],
                 'input_format': plan['input_format'][:1600], 'origin': 'pre-implementation-model-plan'}
        atomic_json(filename, saved)
        return saved, '', cost

    def generate_project(self, project, attempt_root, feedback=None, previous=None):
        from .model_gateway import project_scope
        with project_scope(project):
            return self._generate_project(project, attempt_root, feedback, previous)

    def _generate_project(self, project, attempt_root, feedback=None, previous=None):
        attempt_root = Path(attempt_root)
        attempt_root.mkdir(parents=True, exist_ok=True)
        response_file = attempt_root / 'model-response.json'
        api_ready = self.provider is not None and self.provider.is_generation_ready()
        planning_cost = 0
        if project and project.get('kind') == 'contest-web-app-v1':
            try:
                plan, error, planning_cost = self._acceptance_plan(project, attempt_root, api_ready)
            except FlowError as exc:
                if not api_ready:
                    raise
                raise
            if error:
                model = self.provider.public().get('model') if api_ready else MODEL
                resp = {'is_error': True, 'plan_error': error, 'total_cost_usd': planning_cost, 'modelUsage': {model: {}}}
                atomic_json(response_file, resp)
                return resp
            if plan:
                project = dict(project, input_format=plan['input_format'])
        if api_ready:
            kind = (project or {}).get('kind') or 'schedule-conflicts-v1'
            atomic_json(attempt_root / 'invocation.json', {'provider': self.provider.public(), 'studio_v2': kind == 'contest-web-app-v1', 'tools': []})
            try:
                if kind == 'contest-web-app-v1':
                    resp = self._run_studio_pipeline(project, attempt_root, feedback=feedback, previous=previous)
                else:
                    system_prompt = (
                        '你是资深全栈与智能体应用工程师。只输出合法的单个 JSON 对象，格式严格为 '
                        '{"files":{"index.html":"...","README.md":"..."},"summary":"..."}，禁止包裹解释性前后缀。'
                    )
                    user_prompt = build_generation_prompt(project, feedback, previous)
                    resp = self.provider.generate_artifact(system_prompt, user_prompt, timeout=240)
            except FlowError as exc:
                raise
        elif planning_cost:
            # Keep the second invocation distinct: crash recovery must not settle only part of the attempt.
            resp = self.cli.generate(attempt_root / 'implementation-call', feedback, previous, project=project, budget=0.8)
        else:
            return self.cli.generate(attempt_root, feedback, previous, project=project)
        resp['total_cost_usd'] += planning_cost
        atomic_json(response_file, resp)
        return resp

    def generate(self, attempt_root, feedback=None, previous=None):
        return self.generate_project(None, attempt_root, feedback, previous)


def extract_files(response):
    if response.get('module_error'):
        raise FlowError('INVALID_MODULE', str(response['module_error']))
    if response.get('plan_error'):
        raise FlowError('PLAN_REQUIRED', str(response['plan_error']))
    if response.get('is_error'):
        raise FlowError('MODEL_ERROR', '模型未完成本轮输出，请查看尝试记录。')
    value = response.get('structured_output') or response.get('result')
    if isinstance(value, str):
        value = value.strip()
        if value.startswith('```'):
            value = '\n'.join(value.splitlines()[1:-1])
        try:
            value = json.loads(value)
        except ValueError:
            # Fallback if a custom response returned <<<FILE: index.html>>> blocks directly
            blocks = parse_file_blocks(value)
            if {'index.html', 'README.md'}.issubset(blocks):
                value = {'files': {'index.html': blocks['index.html'], 'README.md': blocks['README.md']}}
            else:
                raise FlowError('INVALID_OUTPUT', '模型输出不是完整 JSON。') from None
    files = value.get('files') if isinstance(value, dict) else None
    if not isinstance(files, dict) or set(files) != {'index.html', 'README.md'}:
        raise FlowError('INVALID_OUTPUT', '模型必须提供 index.html 和 README.md 两个文件。')
    if any(not isinstance(v, str) or not v.strip() for v in files.values()) or sum(len(v.encode('utf-8')) for v in files.values()) > 300_000:
        raise FlowError('INVALID_OUTPUT', '产物内容缺失或超过 300 KB。')
    return files


class BrowserVerifier:
    def verify_project(self, project, source, output):
        output = Path(output)
        output.mkdir(parents=True, exist_ok=True)
        command = [shutil.which('node') or 'node', str(ROOT / 'tools/verify-artifact.mjs')]
        if project and project.get('kind') == 'contest-web-app-v1':
            spec_file = output / 'contract-spec.json'
            contract = project_contract(project)
            saved = plan_path(Path(source).parent.parent.parent, contract)
            if saved.is_file():
                plan = json.loads(saved.read_text(encoding='utf-8'))
                if plan.get('basis_hash') == contract['basis_hash'] and valid_cases(plan.get('cases')):
                    contract['cases'] = plan['cases']
                    contract['case_origin'] = plan.get('origin', 'supplied-fixture')
                    contract['input_format'] = plan.get('input_format', '')
            atomic_json(spec_file, contract)
            command.extend(['--contract', str(spec_file)])
        command.extend([str(source), str(output)])
        try:
            result = subprocess.run(command, cwd=ROOT, env={**os.environ, 'SAITU_PYTHON': sys.executable}, capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=75,
                                    creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            report = output / 'validation.json'
            if report.is_file():
                value = json.loads(report.read_text(encoding='utf-8'))
                if type(value.get('passed')) is bool and isinstance(value.get('checks'), list):
                    return value
            detail = '浏览器验证器未生成有效报告。' + result.stderr[-600:]
        except (OSError, ValueError, subprocess.TimeoutExpired):
            detail = '浏览器验证器启动失败或超时，请检查运行环境。'
        value = {'passed': False, 'checks': [{'name': 'verifier-runtime', 'passed': False, 'detail': detail}], 'screenshots': [], 'infrastructure_error': True}
        atomic_json(output / 'validation.json', value)
        return value

    def verify(self, source, output):
        return self.verify_project(None, source, output)
