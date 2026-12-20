"""Six-Stage Autonomous Contest R&D Blueprint & Modular Synthesis Helpers."""
import json
from pathlib import Path
import re
import shutil
import subprocess

DELEGATIVE_RE = re.compile(
    r'自由发挥|随便|你来定|你帮我|帮我选|帮我做|帮我定|什么都不懂|不懂代码|不会写代码|不会编程|'
    r'自主调研|敲定.*选题|直接给我.*成品|直接做.*成品|能拿奖就行|最能拿奖|围绕「.*」.*构建.*可交互',
    re.I,
)

PARADIGM_SPECS = {
    'spatial-sandbox': {
        'label': '交互式空间拓扑与路径决策沙盘',
        'visual_mandate': (
            '主舞台必须包含高表现力的交互式 <svg viewBox="0 0 760 440"> 空间路网/区域热力拓扑沙盘：'
            '至少绘制 12 个具名真实空间节点（带坐标圆点、文字标注、风险/拥堵色标）、18+ 条带权路径连线、动态危险/积水/高负荷覆盖区；'
            '支持点击任意节点设为起点/终点或施工阻断，并在 SVG 上用醒目高亮粗线对比渲染「传统基线路径（虚线）」与「本系统最优路径（实线强调色）」。'
        ),
        'engine_mandate': (
            '必须实现真实的图论多目标最短路算法（如改进 Dijkstra / A*，综合物理距离、动态环境风险权重、坡度/通行能力约束计算综合阻抗），'
            '严禁用写死的字符串充当路径计算结果！调节降雨/人流/权重滑块或切换节点时，最优路径节点序列、总耗时、风险暴露指数必须真实重算变化。'
        ),
    },
    'digital-twin-console': {
        'label': '端侧感知-决策控制数字孪生仿真控制台',
        'visual_mandate': (
            '主舞台必须包含双视图可视化：1) 交互式 2D 物理竞技场（<canvas width="720" height="400"> 或 <svg viewBox="0 0 720 400">），'
            '直观绘制机器人/智能终端本体位姿、多束激光雷达/视觉扇形感知射线（FOV）、障碍物与目标点（支持点击画布动态新增/移动障碍物或单步推进仿真）；'
            '2) 状态机流转指示条（如 PERCEIVE -> PLAN -> AVOID -> SAFE_HOLD）与多通道 SVG 实时遥测折线波形（端侧时延 ms、功耗 W、安全裕度）。'
        ),
        'engine_mandate': (
            '必须实现真实的端侧几何射线检测/碰撞距离测算、有限状态机转移判定及动态窗口速度采样（DWA）/PID 控制律计算，'
            '并量化评估端侧算力预算、毫秒级控制时延、传感器降级容错与硬件 BOM 商业落地效益。'
        ),
    },
    'document-data-workbench': {
        'label': '复杂文档/表格结构还原与单元格溯源审计台',
        'visual_mandate': (
            '主舞台必须采用专业双栏工作台：1) 真实渲染带行列坐标与数据类型徽章的 HTML <table> 可视化数据网格（直观标出合并表头层级、数值/比例列、缺失单元格黄色预警、勾稽异常红色高亮）'
            '+ 字段数值分布对比 SVG 横向柱状图；2) 右侧结构化问答与勾稽审计面板——点击任意一条问答或审计结论，左侧 HTML 表格中参与计算的对应行与单元格必须联动高亮（溯源闭环）！'
        ),
        'engine_mandate': (
            '必须实现健壮的多分隔符/多级合并表头解析器、数值单位归一化（万/亿/%/货币括号负数）、合计行交叉勾稽核验（明细求和 vs 报表合计行误差检测）、'
            '缺失与离群异常检测、以及带行列坐标证据链（rowIdx, colIdx, formula）的结构化问答推理引擎。'
        ),
    },
    'decision-copilot-studio': {
        'label': '多因子量化评估与分步智能决策工作台',
        'visual_mandate': (
            '主舞台必须包含：1) 多维评价指标 SVG 对比可视化（如五维能力/风险雷达图或双方案分组横向对比柱状图：传统人工方案 vs 智能策略方案）；'
            '2) 结构化业务参数调节台（滑块、策略档位切换、约束条件开关）；3) 带优先级标签、责任角色与预期收益量化的分步可执行 SOP 路线图卡片与风险排雷矩阵表。'
        ),
        'engine_mandate': (
            '必须实现真实的多属性效用加权评分模型、约束冲突检测规则引擎与方案敏感度推演计算，参数滑块或策略档位变化时，多维评分图、风险等级、ROI 投入产出比及行动步骤优先级必须动态重算。'
        ),
    },
    'interactive-bench-lab': {
        'label': '算法建模评测与超参敏感度对比实验室',
        'visual_mandate': (
            '主舞台必须包含：1) 交互式 SVG 双曲线/散点拟合与误差分析图（直观对比 Baseline 基线模型与本方案优化模型在不同阈值/超参下的指标走势或预测拟合曲线）；'
            '2) 细粒度评测样本集推理明细表（展示样本特征、预测值、真实值/置信度、误差贡献与可解释归因权重条）。'
        ),
        'engine_mandate': (
            '必须实现真实的数学统计/回归预测/运筹优化/特征归因计算（含精确的 RMSE / MAE / F1 / 收益夏普或帕累托前沿等专业指标公式），支持超参数或代价权重滑块实时重算全量样本评测结果。'
        ),
    },
    'creative-workflow-canvas': {
        'label': '多轨交互编排与实时视觉预览创作台',
        'visual_mandate': (
            '主舞台必须包含：1) 实时动态 SVG 视觉构图/分镜/交互舞台预览区；2) 多阶段时间轴或节点编排轨道（支持点击切换分镜节点、调节节奏/色彩/叙事张力参数并实时刷新预览画布）。'
        ),
        'engine_mandate': (
            '必须实现结构化分镜/节点状态编排引擎、节奏与视觉张力曲线计算、一致性冲突检查与完整创作脚本/配置导出。'
        ),
    },
}


def is_delegative_or_vague(objective, contest_title=''):
    txt = (objective or '').strip()
    if not txt or len(txt) <= 8:
        return True
    if contest_title and txt == contest_title.strip():
        return True
    if DELEGATIVE_RE.search(txt):
        return True
    return False


def infer_default_paradigm(title, notice_text='', objective=''):
    hay = f'{title} {notice_text[:1200]} {objective}'.lower()
    if re.search(r'机器人|具身|硬件|嵌入式|物联网|传感器|机械臂|地瓜|电子设计|单片机|边缘端|智造', hay):
        return 'digital-twin-console'
    if re.search(r'地图|空间|高德|导航|出行|位置|城市|交通|轨迹|gis|内涝|应急调度|路径', hay):
        return 'spatial-sandbox'
    if re.search(r'表格|文档|知乎|抽取|ocr|报表|财报|合同|病历|知识库|解析|内容理解', hay):
        return 'document-data-workbench'
    if re.search(r'预测|分类|基准|评测|数据集|f1|rmse|排行榜|数据挖掘|数学建模|量化金融|时间序列', hay):
        return 'interactive-bench-lab'
    if re.search(r'游戏|文创|视觉|短剧|音频|非遗|数字艺术|动画|交互叙事', hay):
        return 'creative-workflow-canvas'
    return 'decision-copilot-studio'


def crown_contest_topic(project, provider):
    """Stage 1: Deeply analyze contest notice & user input; autonomously crown a high-scoring product topic."""
    prop = (project or {}).get('proposal') or ((project or {}).get('spec_data') or {}).get('proposal') or {}
    contest = prop.get('contest') or {}
    contest_title = contest.get('title') or (project or {}).get('title') or '创新应用挑战赛'
    notice_text = (contest.get('notice_text') or '')[:4500]
    raw_obj = (prop.get('description') or (project or {}).get('brief') or '').strip()
    revisions = ((project or {}).get('spec_data') or {}).get('revisions') or []
    delegated = is_delegative_or_vague(raw_obj, contest_title)
    default_paradigm = infer_default_paradigm(contest_title, notice_text, '' if delegated else raw_obj)

    criteria_lines = '\n'.join(
        f"- {c.get('label')}: {c.get('value')}" for c in (contest.get('criteria') or [])
    )
    insight_lines = '\n'.join(
        f"- [{i.get('category')}] {i.get('quote')}" for i in (contest.get('deep_insights') or [])
    )

    if provider is not None and provider.is_generation_ready():
        paradigm_options = ', '.join(f'"{k}" ({v["label"]})' for k, v in PARADIGM_SPECS.items())
        if delegated:
            mode_instruction = (
                '【重要：用户处于零指令/全权委托模式】用户没有给出具体业务方向（或输入了“自由发挥/帮我调研选题”等委托语）。'
                '严禁把“自由发挥/拿奖指数/选题助手”做成软件内容！你必须扮演国家级竞赛金牌总教练，深入研读赛题背景与评分维度，'
                '在内部推演 3 个切口精准、痛点尖锐、非套壳且极度适合在浏览器中做惊艳可视化交互演示的候选作品，最终敲定得分潜力第 1 名的冠军选题！'
            )
        else:
            mode_instruction = (
                f'【用户已指定核心参赛方向】："{raw_obj}"。'
                '请严格尊重并围绕该核心方向深化（绝不偏离用户选定的业务领域），为其赋予专业响亮的参赛作品品牌命名、深挖真实痛点数据与非调包核心算法壁垒。'
            )
        rev_note = ('\n用户附加修订要求（必须落实）：\n' + '\n'.join(f'- {r}' for r in revisions)) if revisions else ''

        sys_prompt = (
            '你是顶级科技竞赛（挑战杯/中国国际大学生创新大赛/天池/魔搭/高德黑客松）金牌产品架构师。'
            '只输出单个合法 JSON 对象，字段严格为：\n'
            '{\n'
            '  "product_name": "4-8字响亮品牌名 · 10-18字精准产品副标题",\n'
            '  "short_name": "4-8字品牌名",\n'
            f'  "workspace_paradigm": "从 [{paradigm_options}] 中选最契合的 1 个英文键名",\n'
            '  "pain_point": "60-100字真实行业/人群高频痛点描述（具体到场景与传统方案失效原因）",\n'
            '  "core_innovation": "60-100字核心算法/工程机制创新点（拒绝空泛套壳，写明具体建模/解析/优化机制）",\n'
            '  "crowned_objective": "120-180字完整立项定义：面向谁、解决什么问题、提供什么可视化交互工作台与量化价值",\n'
            '  "killer_features": ["杀手级交互功能1（含具体视觉呈现）", "杀手级交互功能2（含实时参数计算）", "杀手级交互功能3（含对比或溯源闭环）"]\n'
            '}'
        )
        user_prompt = (
            f'目标赛事：{contest_title}\n'
            f'{mode_instruction}{rev_note}\n'
            f'已提取规则：\n{criteria_lines or "- 见赛题正文"}\n'
            f'评审关注线索：\n{insight_lines or "- 创新性、技术深度、交互完成度、实用落地价值"}\n'
            f'官方赛题原文摘录：\n{notice_text or contest_title}'
        )
        try:
            res = provider.chat_json(sys_prompt, user_prompt, timeout=150)
            usage = res.pop('_usage', None)
            paradigm = res.get('workspace_paradigm')
            if paradigm not in PARADIGM_SPECS:
                paradigm = default_paradigm
            if res.get('product_name') and res.get('crowned_objective'):
                return {
                    'product_name': str(res['product_name']).strip()[:72],
                    'short_name': str(res.get('short_name') or str(res['product_name']).split('·')[0]).strip()[:24],
                    'workspace_paradigm': paradigm,
                    'pain_point': str(res.get('pain_point') or '').strip()[:240],
                    'core_innovation': str(res.get('core_innovation') or '').strip()[:240],
                    'crowned_objective': str(res['crowned_objective']).strip()[:360],
                    'killer_features': [str(x).strip()[:120] for x in (res.get('killer_features') or []) if str(x).strip()][:4],
                    'delegated': delegated,
                    '_usage': usage,
                }
        except Exception:
            pass

    # Deterministic smart fallback
    fallback_map = {
        'document-data-workbench': (
            '表析智镜 · 复杂跨页报表结构还原与单元格溯源审计台',
            '企业财务、科研与政务报表中大量存在多级表头、单位混用、缺失值与合计勾稽差错，传统纯文本问答无法定位数据出处且易产生幻觉。',
            '构建多级表头 AST 结构还原、单位自动归一化与跨行列勾稽校验引擎，实现问答结论到原表单元格坐标的双向高亮溯源。',
            '面向复杂表格理解场景打造双栏结构还原与溯源审计工作台，支持多行业复杂报表实时网格渲染、勾稽异常检测、分布图表分析及点击结论高亮原表单元格证据链。',
        ),
        'spatial-sandbox': (
            '智径方舟 · 城市微尺度灾害推演与多目标避险调度沙盘',
            '突发暴雨内涝、大型场馆散场或无障碍出行中，常规导航忽略积水深度、台阶阻断与连廊遮蔽率，导致关键时刻路线失效。',
            '融合空间拓扑路网动态阻抗建模与改进多目标最短路寻优算法，实时对比传统基线路径与安全避险最优路径。',
            '构建交互式空间智能路径推演沙盘，支持点击路网节点动态设障、调节环境风险滑块、SVG 双路径对比可视化与应急资源可达性量化评估。',
        ),
        'digital-twin-console': (
            '灵眸巡航 · 端侧多传感器融合避障与状态机数字孪生台',
            '具身机器人在窄门、杂物通道与传感器突发遮挡场景下易发生碰撞或死锁，缺乏低成本可复现的端侧感知控制联调沙盘。',
            '结合 2D 射线感知碰撞测算、分层有限状态机（FSM）容错降级与动态窗口速度规划，兼顾硬实时低时延与端侧低功耗约束。',
            '打造具身机器人端侧数字孪生仿真控制台，提供交互式 2D 避障竞技场、动态障碍投放、传感器故障注入开关与毫秒级时延功耗遥测波形。',
        ),
    }
    pname, pain, innov, cobj = fallback_map.get(default_paradigm, (
        f'{contest_title[:12]} · 智能量化决策与可视化工作台',
        '真实业务决策中多源约束交织、人工经验评估效率低且缺乏可解释量化依据。',
        '采用多因子效用加权建模、硬约束冲突检测与方案敏感度实时仿真对比。',
         raw_obj if not delegated else f'围绕「{contest_title}」核心痛点构建集参数推演、SVG 多维对比可视化、可解释追踪与报告导出于一体的专业参赛产品。',
    ))
    if not delegated:
        pname = project.get('title') or raw_obj[:40]
        pain, innov = raw_obj, ''
    return {
        'product_name': pname,
        'short_name': pname.split('·')[0].strip(),
        'workspace_paradigm': default_paradigm,
        'pain_point': pain,
        'core_innovation': innov,
        'crowned_objective': cobj if delegated else raw_obj,
        'killer_features': [
            PARADIGM_SPECS[default_paradigm]['visual_mandate'][:90],
            '内置 4 组高拟真典型与极端边界测试案例，首屏即刻呈现完整动态运行态',
            '多维参数滑块实时重算 + 基线方案量化对比 + 一键导出分析报告',
        ],
        'delegated': delegated,
        '_usage': None,
    }


def synthesize_product_blueprint(project, crowned, provider):
    """Stage 2: Generate concrete engineering blueprint (Controls, Formulas, 4 Preset Datasets, Visual Stage Spec)."""
    paradigm = crowned['workspace_paradigm']
    pspec = PARADIGM_SPECS[paradigm]
    prop = (project or {}).get('proposal') or ((project or {}).get('spec_data') or {}).get('proposal') or {}
    contest = prop.get('contest') or {}
    contest_title = contest.get('title') or (project or {}).get('title') or ''
    notice_text = (contest.get('notice_text') or '')[:3000]
    revisions = ((project or {}).get('spec_data') or {}).get('revisions') or []

    if provider is not None and provider.is_generation_ready():
        sys_prompt = (
            '你是首席系统架构师与数据科学家。请将已定稿的参赛立项转化为可直接编码的精确《产品与算法工程蓝图》JSON。'
            '只输出单个合法 JSON 对象，结构严格为：\n'
            '{\n'
            '  "visual_stage_title": "核心可视化主舞台标题",\n'
            '  "visual_spec": "详细描述 SVG/Canvas/交互表格的几何布局、图层元素、颜色编码与鼠标点击联动行为（120字内）",\n'
            '  "controls": [\n'
            '    {"key":"英文参数名","label":"中文控件名","type":"range|select|checkbox","spec":"取值范围与单位，以及改变它如何影响核心算法输出"}\n'
            '  ],\n'
            '  "algorithm_steps": [\n'
            '    "步骤1：具体数据结构与解析逻辑",\n'
            '    "步骤2：具体数学公式/图搜索/状态机/统计核验逻辑",\n'
            '    "步骤3：基线对比与可解释归因输出逻辑"\n'
            '  ],\n'
            '  "presets": [\n'
            '    {"id":"case1","name":"标杆场景名（4-8字）","tag":"典型高光","summary":"包含的具体真实业务数据规模与预期高光结论"},\n'
            '    {"id":"case2","name":"多约束场景名","tag":"复杂权衡","summary":"..."},\n'
            '    {"id":"case3","name":"异常边界场景名","tag":"异常排障","summary":"..."},\n'
            '    {"id":"case4","name":"高压对比场景名","tag":"极限评测","summary":"..."}\n'
            '  ],\n'
            '  "kpis": [\n'
            '    {"key":"kpi1","label":"核心量化指标名","unit":"单位","desc":"计算口径与对比基准"}\n'
            '  ]\n'
            '}'
        )
        rev_str = ('\n用户修订要求：\n' + '\n'.join(f'- {r}' for r in revisions)) if revisions else ''
        user_prompt = (
            f'目标赛事：{contest_title}\n'
            f'正式产品名：{crowned["product_name"]}\n'
            f'选定工作台范式：{paradigm}（{pspec["label"]}）\n'
            f'范式视觉硬性要求：{pspec["visual_mandate"]}\n'
            f'范式算法硬性要求：{pspec["engine_mandate"]}\n'
            f'解决痛点：{crowned["pain_point"]}\n'
            f'核心创新：{crowned["core_innovation"]}\n'
            f'产品目标：{crowned["crowned_objective"]}{rev_str}\n'
            f'赛题补充背景：\n{notice_text[:1800]}'
        )
        try:
            bp = provider.chat_json(sys_prompt, user_prompt, timeout=150)
            usage = bp.pop('_usage', None)
            if bp.get('presets') and bp.get('algorithm_steps'):
                bp['product_name'] = crowned['product_name']
                bp['short_name'] = crowned['short_name']
                bp['workspace_paradigm'] = paradigm
                bp['paradigm_label'] = pspec['label']
                bp['visual_mandate'] = pspec['visual_mandate']
                bp['engine_mandate'] = pspec['engine_mandate']
                bp['pain_point'] = crowned['pain_point']
                bp['core_innovation'] = crowned['core_innovation']
                bp['crowned_objective'] = crowned['crowned_objective']
                bp['killer_features'] = crowned['killer_features']
                bp['_usage'] = usage
                return bp
        except Exception:
            pass

    return {
        'product_name': crowned['product_name'],
        'short_name': crowned['short_name'],
        'workspace_paradigm': paradigm,
        'paradigm_label': pspec['label'],
        'visual_mandate': pspec['visual_mandate'],
        'engine_mandate': pspec['engine_mandate'],
        'visual_stage_title': pspec['label'],
        'visual_spec': pspec['visual_mandate'],
        'pain_point': crowned['pain_point'],
        'core_innovation': crowned['core_innovation'],
        'crowned_objective': crowned['crowned_objective'],
        'killer_features': crowned['killer_features'],
        'controls': [
            {'key': 'sensitivity', 'label': '风险/异常权重系数', 'type': 'range', 'spec': '0.2 - 2.0，实时改变算法惩罚项与决策排序'},
            {'key': 'threshold', 'label': '置信/安全阈值', 'type': 'range', 'spec': '50 - 95 (%)，触发告警或备选方案切换'},
            {'key': 'strategyMode', 'label': '优化策略模式', 'type': 'select', 'spec': '均衡最优 / 极致安全 / 效率优先 三档对比'},
        ],
        'algorithm_steps': [
            '步骤1：解析预设结构化数据或自定义文本/表格输入，完成字段归一化与合法性边界校验',
            f'步骤2：{pspec["engine_mandate"]}',
            '步骤3：生成基线方案 vs 本方案量化收益对比、可视化几何数据（visualData）与带溯源索引的分步推理解释',
        ],
        'presets': [
            {'id': 'case1', 'name': '标杆高光案例', 'tag': '默认演示', 'summary': '完整高拟真行业主场景数据，直观呈现核心可视化与最优成效'},
            {'id': 'case2', 'name': '多维约束权衡', 'tag': '复杂决策', 'summary': '多目标冲突场景，验证参数调节与策略切换动态表现'},
            {'id': 'case3', 'name': '异常边界排障', 'tag': '鲁棒核验', 'summary': '含缺失/冲突/极端干扰样本，展示告警定位与容错兜底'},
            {'id': 'case4', 'name': '高压基准对比', 'tag': '量化提效', 'summary': '大规模密集节点/明细样本，凸显相比传统基线的显著优势'},
        ],
        'kpis': [
            {'key': 'score', 'label': '综合效能指数', 'unit': '分', 'desc': '多目标加权综合评分'},
            {'key': 'accuracy', 'label': '解析/决策准确率', 'unit': '%', 'desc': '核验通过率'},
            {'key': 'gain', 'label': '较基线提效幅度', 'unit': '%', 'desc': '与传统方案对比增益'},
            {'key': 'latency', 'label': '端侧计算耗时', 'unit': 'ms', 'desc': '纯本地推理时延'},
        ],
        '_usage': None,
    }


FILE_BLOCK_RE = re.compile(
    r'<<<FILE:\s*([A-Za-z0-9_./-]+)\s*>>>\s*\n?(.*?)\s*<<<END_FILE>>>',
    re.S,
)


def strip_outer_fence(code):
    s = (code or '').strip()
    s = re.sub(r'^<<<FILE:[^>]*>>>\s*', '', s)
    s = re.sub(r'\s*<<<END_FILE>>>\s*$', '', s)
    s = re.sub(r'\s*<{1,3}(?:END_FILE)?\s*$', '', s)
    s = s.strip()
    if s.startswith('```'):
        lines = s.splitlines()
        if len(lines) >= 2 and lines[-1].strip().startswith('```'):
            return '\n'.join(lines[1:-1]).strip()
        return '\n'.join(lines[1:]).strip()
    return s


def parse_file_blocks(raw_text):
    """Extract verbatim files emitted with <<<FILE: name>>> ... <<<END_FILE>>> or typed markdown fences."""
    text = raw_text or ''
    out = {}
    starts = list(re.finditer(r'<<<FILE:\s*([A-Za-z0-9_./-]+)\s*>>>', text))
    if starts:
        for idx, m in enumerate(starts):
            fname = m.group(1).strip().lstrip('./')
            chunk_start = m.end()
            chunk_end = starts[idx + 1].start() if idx + 1 < len(starts) else len(text)
            chunk = text[chunk_start:chunk_end]
            end_m = re.search(r'<<<END_FILE>>>', chunk)
            if end_m:
                chunk = chunk[:end_m.start()]
            out[fname] = strip_outer_fence(chunk)
        return out
    typed_fences = re.findall(r'```(javascript|js|html|css|markdown|md)?\s*\n(.*?)```', text, re.S | re.I)
    if len(typed_fences) == 1:
        lang, body = typed_fences[0]
        clean = strip_outer_fence(body)
        res = {'_single': clean}
        l_low = (lang or '').lower()
        if l_low == 'css':
            res['styles.css'] = clean
        elif l_low == 'html':
            res['body.html'] = clean
        elif l_low in ('js', 'javascript'):
            res['ui.js'] = clean
            res['engine.js'] = clean
        return res
    if len(typed_fences) >= 2:
        for lang, body in typed_fences:
            l_low = (lang or '').lower()
            clean = strip_outer_fence(body)
            if l_low == 'css' and 'styles.css' not in out:
                out['styles.css'] = clean
            elif l_low == 'html' and 'body.html' not in out:
                out['body.html'] = clean
            elif l_low in ('js', 'javascript') and 'ui.js' not in out:
                out['ui.js'] = clean
            elif l_low in ('md', 'markdown') and 'README.md' not in out:
                out['README.md'] = clean
        if out:
            return out
    return {}


def fallback_studio_shell(blueprint):
    """Deterministic responsive 5-zone studio CSS + HTML shell if Stage 4A omits a block."""
    title = (blueprint or {}).get('product_name') or '智能参赛工作台'
    paradigm = (blueprint or {}).get('paradigm_label') or '交互决策工作台'
    stage_title = (blueprint or {}).get('visual_stage_title') or paradigm
    css = """*,*::before,*::after{box-sizing:border-box}
html,body{margin:0;padding:0;background:#F8FAFC;color:#0F172A;font-family:-apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC","Microsoft YaHei",sans-serif;font-size:14px;line-height:1.55;overflow-x:hidden}
.studio-wrap{max-width:1320px;margin:0 auto;padding:20px 24px 40px;display:flex;flex-direction:column;gap:16px}
.studio-header{display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;background:#FFFFFF;border:1px solid #E2E8F0;border-radius:12px;padding:14px 20px}
.brand-group{display:flex;align-items:center;gap:12px;flex-wrap:wrap;min-width:0}
.brand-badge{width:34px;height:34px;border-radius:8px;background:#2563EB;color:#FFF;font-weight:700;display:inline-flex;align-items:center;justify-content:center;flex-shrink:0}
#app-title{margin:0;font-size:18px;font-weight:700;color:#0F172A}
.paradigm-pill{font-size:12px;padding:3px 10px;border-radius:999px;background:#EFF6FF;color:#2563EB;font-weight:600}
.header-actions{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
button{font:inherit;cursor:pointer;border-radius:8px;border:1px solid #CBD5E1;background:#FFFFFF;color:#0F172A;padding:7px 14px;font-weight:500}
button:hover{background:#F1F5F9}
button.primary,#run-action{background:#2563EB;border-color:#2563EB;color:#FFFFFF}
button.primary:hover,#run-action:hover{background:#1D4ED8}
#toast-msg{font-size:12px;color:#059669;font-weight:500}
#preset-bar{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:12px}
.preset-card{text-align:left;padding:12px 14px;border-radius:12px;border:1px solid #E2E8F0;background:#FFFFFF;display:flex;flex-direction:column;gap:4px}
.preset-card.active,.preset-card[aria-pressed="true"]{border:2px solid #2563EB;background:#F8FAFF}
#kpi-strip{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:12px}
.kpi-card{background:#FFFFFF;border:1px solid #E2E8F0;border-radius:12px;padding:14px 16px;font-variant-numeric:tabular-nums}
.kpi-val{font-size:22px;font-weight:700;color:#0F172A;margin:4px 0}
.studio-main{display:grid;grid-template-columns:minmax(0,1.65fr) minmax(300px,1fr);gap:16px;align-items:start}
.panel{background:#FFFFFF;border:1px solid #E2E8F0;border-radius:12px;padding:16px 18px;min-width:0;overflow:hidden}
.panel-title{margin:0 0 12px;font-size:15px;font-weight:600;color:#0F172A}
#visual-stage{width:100%;min-height:360px;overflow-x:auto}
#visual-stage svg,#visual-stage canvas{max-width:100%;height:auto;display:block}
table{width:100%;border-collapse:collapse;font-size:13px;font-variant-numeric:tabular-nums}
th,td{padding:8px 10px;border:1px solid #E2E8F0;text-align:left}
th{background:#F1F5F9;font-weight:600}
.cell-warn{background:#FEF3C7;color:#92400E;font-weight:600}
.cell-error{background:#FEE2E2;color:#991B1B;font-weight:600}
.row-highlight,td.active-cell{outline:2px solid #2563EB;background:#EFF6FF}
#control-panel{display:flex;flex-direction:column;gap:12px;margin-bottom:16px}
.ctrl-row{display:flex;flex-direction:column;gap:4px}
.ctrl-row input[type="range"],.ctrl-row select{width:100%}
#result-panel{display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:12px}
.trace-item{padding:12px 14px;border:1px solid #E2E8F0;border-radius:10px;background:#F8FAFC;cursor:pointer}
.trace-item.active{border-color:#2563EB;background:#EFF6FF}
.custom-bar{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:12px;align-items:end}
#scenario-input{width:100%;padding:10px 12px;border:1px solid #CBD5E1;border-radius:8px;font:inherit;resize:vertical}
@media(max-width:920px){.studio-wrap{padding:12px}.studio-main,.custom-bar{grid-template-columns:1fr}}"""
    t_esc = title.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')
    p_esc = paradigm.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')
    s_esc = stage_title.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')
    html = f"""<div class="studio-wrap">
  <header class="studio-header">
    <div class="brand-group">
      <span class="brand-badge">{t_esc[:1]}</span>
      <h1 id="app-title">{t_esc}</h1>
      <span class="paradigm-pill">{p_esc}</span>
    </div>
    <div class="header-actions">
      <span id="toast-msg" aria-live="polite"></span>
      <button type="button" id="export-btn">复制分析报告</button>
      <button type="button" id="reset-btn">重置默认</button>
    </div>
  </header>
  <section id="preset-bar" aria-label="预设场景切换"></section>
  <section id="kpi-strip" aria-label="核心量化指标"></section>
  <div class="studio-main">
    <section class="panel">
      <h2 class="panel-title">{s_esc}</h2>
      <div id="visual-stage"></div>
    </section>
    <aside class="panel">
      <h2 class="panel-title">实时参数与基线对比</h2>
      <div id="control-panel"></div>
      <div id="comparison-panel"></div>
    </aside>
  </div>
  <section class="panel">
    <h2 class="panel-title">可解释推理与单元格溯源链</h2>
    <div id="result-panel"></div>
  </section>
  <section class="panel">
    <h2 class="panel-title">自定义样本与指令验证</h2>
    <div class="custom-bar">
      <textarea id="scenario-input" rows="3" placeholder="输入自定义测试数据或分析问题"></textarea>
      <button type="button" id="run-action" class="primary">执行自定义推演</button>
    </div>
  </section>
</div>"""
    return css, html


def build_readme_from_blueprint(project, blueprint):
    from .acceptance import project_contract
    contract = project_contract(project)
    return '\n'.join([
        f"# {project.get('title') or blueprint.get('product_name') or '作品'}",
        '', '## 已批准目标', contract['objective'], '', '## 本地使用',
        '打开 app/index.html，输入自己的样本并运行，再检查结果区。', contract['workflow'],
        '', '## 验证范围', '具体样本、输出和未覆盖的立项要求见 evidence/validation.json。',
        '复测命令见 REPRODUCE.md。', '',
    ])


def check_js_syntax(js_code, work_dir, name='check.js'):
    """Run `node --check` on generated JS in <100ms; returns (ok, error_msg)."""
    if not js_code.strip():
        return False, '模块为空，需实现完整业务逻辑。'
    node_exe = shutil.which('node') or 'node'
    work_dir = Path(work_dir)
    work_dir.mkdir(parents=True, exist_ok=True)
    target = work_dir / name
    target.write_text(js_code, encoding='utf-8', newline='\n')
    try:
        res = subprocess.run(
            [node_exe, '--check', str(target)],
            capture_output=True,
            text=True,
            encoding='utf-8',
            errors='replace',
            timeout=8,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
        )
        if res.returncode == 0:
            return True, ''
        return False, (res.stderr or res.stdout or 'JavaScript syntax error').strip()[:800]
    except Exception as exc:
        return False, str(exc)


def safe_inline_script(js_code):
    """Prevent accidental </script> or <!-- sequences inside JS literals from breaking inline HTML."""
    return re.sub(r'</(script)', r'<\/\1', js_code or '', flags=re.I)


def safe_inline_style(css_code):
    return re.sub(r'</(style)', r'<\/\1', css_code or '', flags=re.I)


def bundle_studio_files(product_title, styles_css, body_html, engine_js, ui_js):
    """Deterministically assemble modular studio files into a clean, self-contained offline index.html."""
    body_clean = (body_html or '').strip()
    body_match = re.search(r'<body[^>]*>(.*)</body>', body_clean, re.S | re.I)
    if body_match:
        body_clean = body_match.group(1).strip()
    body_clean = re.sub(r'<script\b[^>]*\bsrc\s*=[^>]*>\s*</script>', '', body_clean, flags=re.I)
    body_clean = re.sub(r'<link\b[^>]*\bhref\s*=[^>]*>', '', body_clean, flags=re.I)

    title_escaped = (
        str(product_title or '参赛作品工作台')
        .replace('&', '&amp;')
        .replace('<', '&lt;')
        .replace('>', '&gt;')
    )
    return (
        '<!DOCTYPE html>\n'
        '<html lang="zh-CN">\n'
        '<head>\n'
        '  <meta charset="utf-8">\n'
        '  <meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f'  <title>{title_escaped}</title>\n'
        '  <style>\n'
        '/* === MODULE 1: COMPETITION WORKSPACE DESIGN SYSTEM (styles.css) === */\n'
        f'{safe_inline_style(styles_css)}\n'
        '  </style>\n'
        '</head>\n'
        '<body>\n'
        f'{body_clean}\n'
        '  <script>\n'
        '/* === MODULE 2: DOMAIN ENGINE & REALISTIC DATASETS (engine.js) === */\n'
        f'{safe_inline_script(engine_js)}\n'
        'window.__engineRunContestApp = window.runContestApp;\n'
        '  </script>\n'
        '  <script>\n'
        '/* === MODULE 3: INTERACTIVE WORKSPACE & VISUALIZATION (ui.js) === */\n'
        f'{safe_inline_script(ui_js)}\n'
        '/* === MODULE 4: CONTRACT GUARD === */\n'
        '(function(){\n'
        '  var eng = window.__engineRunContestApp;\n'
        '  if (typeof eng === "function" && window.runContestApp !== eng) {\n'
        '    var uiFn = window.runContestApp;\n'
        '    window.runContestApp = function(input) {\n'
        '      var res = eng(input);\n'
        '      if (res && typeof res === "object" && typeof res.valid === "boolean") return res;\n'
        '      return typeof uiFn === "function" ? uiFn(input) : res;\n'
        '    };\n'
        '  }\n'
        '})();\n'
        '  </script>\n'
        '</body>\n'
        '</html>\n'
    )
