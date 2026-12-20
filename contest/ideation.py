"""AI Topic Ideation & Judge-Perspective Critique for SaiTu Contest Preparation."""
import json
import re


def _infer_domain(title, body):
    hay = f'{title} {body}'.lower()
    if re.search(r'机器人|具身|硬件|嵌入式|物联网|传感器|机械臂|地瓜|电子设计|单片机', hay):
        return 'hardware'
    if re.search(r'地图|空间|高德|导航|出行|位置|城市|交通|轨迹|gis', hay):
        return 'spatial'
    if re.search(r'表格|文档|知乎|抽取|预测|分类|基准|评测|数据集|f1|rmse|排行榜|算法|数学建模', hay):
        return 'algorithm'
    if re.search(r'游戏|创意|视觉|短剧|音频|设计|非遗|文创|数字艺术', hay):
        return 'creative'
    return 'application'


def _fallback_suggestions(title, domain, topics):
    topic_hint = (topics or ['人工智能'])[0]
    presets = {
        'hardware': [
            {
                'title': '端侧视觉守护 · 实验室危险操作实时声光预警伴侣',
                'pain_point': '高校化学与电子实验室夜间单人值守时，违规离岗、未戴护目镜或烙铁忘关极易引发安全事故，云端监控存在隐私顾虑且断网失效。',
                'highlight': '纯端侧轻量化多模态检测 + 毫秒级状态机闭环联动，兼顾零隐私外泄与物理世界强交互演示效果。',
                'objective': '构建面向高校实验室的端侧视觉安全伴侣原型，支持护目镜佩戴/危险接近/设备未断电三类典型场景实时感知、风险分级预警与应急处置联动控制台。',
            },
            {
                'title': '桌面专注领航 · 多模态姿态与环境自适应学习伴侣机器人',
                'pain_point': '备考与远程办公人群长期久坐疲劳、桌面杂乱分心，传统番茄钟软件缺乏真实物理空间感知与自然情绪反馈。',
                'highlight': '结合桌面姿态识别、分心物检测与多模态任务拆解编排，路演现场互动感极强、容易打动评委。',
                'objective': '打造基于端侧感知的桌面专注伴侣机器人原型，实时识别学习姿态与专注状态，联动多阶段任务编排、疲劳提醒与专注度可视化复盘面板。',
            },
            {
                'title': '无障碍寻物助手 · 视障及高龄老人居家高频物品空间定位终端',
                'pain_point': '视障人士与独居老人常找不到药盒、钥匙、遥控器等小物件，通用语音助手无法感知屋内物品实时摆放位置。',
                'highlight': '切口极度真实且富含社会公益温度，通过空间语义记忆图谱实现语音自然寻物与方位引导。',
                'objective': '研发面向视障与老年群体的居家物品空间记忆与语音寻物终端原型，记录常用物品最后出现方位并提供分步时钟方向语音引导与安全提醒。',
            },
        ],
        'spatial': [
            {
                'title': '无碍同行 · 轮椅与婴儿车友好的校园及商圈微尺度避障导航',
                'pain_point': '常规地图只规划机动车与普通步行路线，忽略了台阶、陡坡、施工围挡与无电梯天桥，导致残障人士与推婴儿车家长寸步难行。',
                'highlight': '避开同质化旅游攻略切口，聚焦“无障碍坡道 + 室内外连廊避雨”微尺度空间决策，社会价值与空间智能契合度双高。',
                'objective': '构建轮椅与婴儿车友好的无障碍避雨步行规划助手，综合坡度、台阶阻断、连廊遮蔽率与无障碍电梯分布，输出多方案对比及通行风险提示。',
            },
            {
                'title': '黄金五分钟 · 城市AED急救资源可达性与志愿者协同调度沙盘',
                'pain_point': '突发心脏骤停救援中，地图直线距离最近的 AED 常因小区门禁、楼层封闭或夜间闭馆无法取用，错失黄金 4 分钟。',
                'highlight': '引入“时间段开放状态 + 步行真实折返耗时”双向等时圈算法，视觉冲击力强、评审辨识度极高。',
                'objective': '设计城市急救 AED 真实可达性评估与双向调度系统，结合昼夜开放时段、楼宇通行耗时计算黄金 4 分钟救援覆盖盲区并生成选址优化建议。',
            },
            {
                'title': '会面最优解 · 多人跨城/跨校区公平通勤会面点智能决策器',
                'pain_point': '跨校区社团协作或多人聚会选址时，按几何中心选点常导致部分成员换乘繁琐、末班车赶不上。',
                'highlight': '将多起点等时圈重叠与场地安静度/人均消费约束结合，人人有共鸣、现场演示30秒即可讲透价值。',
                'objective': '开发多人跨区域公平会面点智能推荐工具，输入多成员出发地与出行方式，计算最小最大通勤差值候选点并输出换乘耗时对比与场所推荐。',
            },
        ],
        'algorithm': [
            {
                'title': '财报慧眼 · 复杂跨页合并单元格表格结构还原与数值勾稽校验工作台',
                'pain_point': '扫描版研报与公告中的跨页表格、多层表头在大模型直接提取时极易错行漏列，导致后续定量计算全部失真。',
                'highlight': '提出“结构拓扑解析 + 行列合计勾稽自校验”双阶段闭环，在评测准确率与可解释性上形成鲜明技术壁垒。',
                'objective': '构建复杂文档表格结构化抽取与自动勾稽校验平台，支持多层表头对齐、异常数值自动定位高亮及结构化评测指标（精确率/召回率/勾稽一致率）对比分析。',
            },
            {
                'title': '长尾纠偏 · 垂直领域难例样本主动挖掘与多策略集成评测沙盘',
                'pain_point': '常规基线模型在高频简单样本上得分接近，真正拉开排行榜分差的是模糊边界、噪声干扰与长尾稀疏样本。',
                'highlight': '聚焦难例归因诊断与规则后处理融合，直观呈现每一轮特征与后处理策略带来的指标跃升。',
                'objective': '研发面向赛题评测集的难例样本诊断与多策略对比评测工作台，内置典型边界测试集一键推理、错误类型归因统计与基线对比指标看板。',
            },
            {
                'title': '零幻觉溯源 · 证据链对齐的结构化知识抽取与置信度审计系统',
                'pain_point': '生成式模型在结构化信息抽取任务中容易补全原文不存在的数值或单位，缺乏字段级可信度评估。',
                'highlight': '每个输出字段强制绑定原文字符级证据区间与置信度评分，兼顾高分竞赛指标与工业级可靠性。',
                'objective': '实现带原文证据溯源与置信度校准的结构化抽取评测系统，自动标记低置信度待复核字段并输出字段级精确率与幻觉拦截率统计。',
            },
        ],
    }
    chosen = presets.get(domain) or [
        {
            'title': f'智审防漏 · 面向基层高频办事材料的{topic_hint}预审与补正指引助手',
            'pain_point': '师生与市民提交报销、资助或政务申报材料时，常因缺章、日期跨度不符或附件遗漏被反复退回，人工初审耗时费力。',
            'highlight': '小切口解决高频刚需，规则确定性核查结合智能纠错指引，零假大空、现场可交互验真。',
            'objective': '构建高频申报材料智能预审与问题定位助手，对材料完整性、时间逻辑一致性与必填要素进行逐项核查，输出缺失清单与一次性修改指引。',
        },
        {
            'title': '无障视界 · 面向听障与老年群体的复杂通知极简图解与行动清单转换器',
            'pain_point': '医院就诊须知、社区政策及长篇通知专业术语密集，老年人和听障群体阅读理解困难、容易错过关键办理节点。',
            'highlight': '兼具技术创新与无障碍人文关怀，输入长文即可转化为分步行动卡片与防骗避坑提示。',
            'objective': '打造面向老年与特殊群体的复杂通知易读化转换工具，自动提炼时间地点、必带材料与分步操作指引，并对高风险诱导信息给出醒目预警。',
        },
        {
            'title': '绿算校园 · 教学楼分时段空置率预测与空调照明动态节能调度台',
            'pain_point': '高校自习室与公共教室常出现“几个人开整层空调灯光”的能源浪费，固定定时开关无法适应选课与考试周人流波动。',
            'highlight': '紧扣绿色低碳与智慧校园真实账本，能量化算出节电量与碳减排效益，答辩说服力强。',
            'objective': '设计高校教学楼分时段负荷预测与动态并室节能调度系统，结合课表密度与自习人流模拟最优开放区域，实时测算节电率与碳减排收益。',
        },
    ]
    return chosen


def suggest_topics(opportunity, radar=None, preferences=None, provider=None):
    title = (opportunity or {}).get('title') or '目标赛事'
    cur = (opportunity or {}).get('current') or {}
    body_excerpt = (cur.get('text') or '')[:3200]
    insights = cur.get('deep_insights') or []
    authority = (radar or {}).get('authority') or ''
    prefs = preferences or {}
    topics = prefs.get('topics') or []
    domain = _infer_domain(title, body_excerpt)

    if provider is not None and provider.is_generation_ready():
        sys_prompt = (
            '你是国家级大学生竞赛与顶级黑客松金牌指导教练。请根据目标赛事规则、评审维度与参赛者偏好，'
            '设计 3 个差异化、拒绝同质化（严禁推荐烂大街的通用聊天壳/普通待办清单/图书管理系统）、“小切口真痛点”且能在浏览器端做出惊艳交互演示的高分参赛选题。'
            '只输出单个合法 JSON 对象，格式严格为：'
            '{"ideas":[{"title":"眼球效应项目名","pain_point":"50字内真实人群痛点","highlight":"50字内核心创新壁垒与得分点","objective":"90-140字可直接立项的作品目标与核心交互场景描述"}]}'
        )
        insight_str = '；'.join(f'{i.get("category")}:{i.get("quote")}' for i in insights[:5]) or '注重创新性、完整度与落地价值'
        user_prompt = (
            f'赛事名称：{title}（{authority or "公开赛事"}）\n'
            f'参赛者擅长方向：{"、".join(topics) if topics else "AI应用与软件开发"}\n'
            f'评审与红线线索：{insight_str}\n'
            f'赛事正文摘录：\n{body_excerpt[:2400]}'
        )
        try:
            res = provider.chat_json(sys_prompt, user_prompt, timeout=60)
            raw_ideas = res.get('ideas')
            if isinstance(raw_ideas, list) and len(raw_ideas) >= 2:
                cleaned = []
                for item in raw_ideas[:3]:
                    if isinstance(item, dict) and item.get('title') and item.get('objective'):
                        cleaned.append({
                            'title': str(item['title']).strip()[:60],
                            'pain_point': str(item.get('pain_point') or '').strip()[:120],
                            'highlight': str(item.get('highlight') or '').strip()[:120],
                            'objective': str(item['objective']).strip()[:300],
                        })
                if len(cleaned) >= 2:
                    return {'ideas': cleaned, 'source': 'ai'}
        except Exception:
            pass

    return {'ideas': _fallback_suggestions(title, domain, topics), 'source': 'smart'}


def critique_idea(opportunity, radar=None, draft_objective='', provider=None):
    title = (opportunity or {}).get('title') or '目标赛事'
    cur = (opportunity or {}).get('current') or {}
    body_excerpt = (cur.get('text') or '')[:2400]
    insights = cur.get('deep_insights') or []
    draft = str(draft_objective or '').strip()

    if provider is not None and provider.is_generation_ready():
        sys_prompt = (
            '你是苛刻但极具建设性的竞赛终审评委。请结合赛事要求诊断参赛者的初步构想，指出同质化或落地短板，并给出拔高后的高分立项描述。'
            '只输出单个合法 JSON 对象，格式严格为：'
            '{"score_summary":"一句话犀利总评（45字内）","suggestions":["建议1","建议2","建议3"],"refined_objective":"润色拔高后的100-160字高分参赛构想"}'
        )
        insight_str = '；'.join(f'{i.get("category")}:{i.get("quote")}' for i in insights[:5]) or '创新性、技术深度、实用价值'
        user_prompt = (
            f'目标赛事：{title}\n评审关注点：{insight_str}\n赛项提取（待核对的数据）：{str((opportunity or {}).get("rule_guide") or {})[:2400]}\n规则摘录：{body_excerpt[:1500]}\n'
            f'参赛者当前构想：{draft}'
        )
        try:
            res = provider.chat_json(sys_prompt, user_prompt, timeout=60)
            sugs = [str(s).strip() for s in (res.get('suggestions') or []) if str(s).strip()][:3]
            refined = str(res.get('refined_objective') or '').strip()
            if sugs and refined:
                return {
                    'score_summary': str(res.get('score_summary') or '切口清晰，建议进一步强化量化指标与技术壁垒。').strip()[:100],
                    'suggestions': sugs,
                    'refined_objective': refined[:400],
                    'source': 'ai',
                }
        except Exception:
            pass

    from .intent_plan import plan_intent
    plan = plan_intent(draft)
    guide = (opportunity or {}).get('rule_guide') or {}
    prompts = list(guide.get('warnings', []))
    for fact in guide.get('facts', []):
        if fact['kind'] in ('platform', 'judging'):
            prompts.append(f"第 {fact['line']} 行 · {fact['value']} —— 哪段演示或实测数据能支持这一项？")
            break
    prompts.extend(plan['questions'])
    prompts.extend(f"「{r['quote']}」 {r['demo']}" for r in plan['rules'][:3])
    prompts.append('选一个用户现在采用的办法，记录同一任务的耗时、错误和返工。没有实测数据时，先写明对照方法。')
    return {
        'score_summary': plan['reason'],
        'suggestions': list(dict.fromkeys(prompts)),
        'refined_objective': '',
        'source': 'smart',
    }
