"""Business checks selected from the project brief before generating the candidate."""
import json
import re

from .store import digest


def project_contract(project):
    spec = project.get('spec_data') or {}
    proposal = project.get('proposal') or spec.get('proposal') or {}
    contest = proposal.get('contest') or {}
    objective = proposal.get('description') or project.get('brief', '')
    revisions = spec.get('revisions', [])
    # Runtime quota and retry counters must not change the acceptance samples.
    basis = {'title': project.get('title'), 'proposal': proposal, 'revisions': revisions}
    text = ' '.join([objective, str(project.get('title') or ''), json.dumps(contest, ensure_ascii=False)])
    if re.search(r'复杂表格识别|表格结构还原', text) and re.search(r'Excel|可评分', text, re.I):
        profile = 'table-workbook'
        workflow = '解析用户的表格及带文本层的 PDF 表单，按题求和，从页面下载含本次答案的真实 XLSX。自定义文本支持两列表格与合计问题。'
    elif re.search(r'论文|PaperLens', text, re.I) and re.search(r'公式|推导', text):
        profile = 'paper-notes'
        workflow = '从本地 PDF 选中公式并定位原页，支持代值、定义域和反例验证，导出含公式、代值、结论和页码的 Markdown 笔记。'
    else:
        profile = 'scenario'
        workflow = '使用用户给出的实际业务数据，展示可以核对的结果；换一项输入时重新计算。'
    # Extract explicit requested downloads; prose about reading XLSX alone is not an export requirement.
    requirements_text = '\n'.join([objective, *proposal.get('requirements', []),
                                   *proposal.get('deliverables', []), *revisions])
    formats = []
    for fmt, alias in [('xlsx', r'Excel|xlsx'), ('csv', 'csv'), ('json', 'json'), ('md', r'Markdown|\.md'), ('txt', r'\.txt')]:
        if re.search(r'(?:导出|下载|提交|输出|生成)[^。；，\n]{0,40}(?:' + alias + r')', requirements_text, re.I):
            formats.append(fmt)
    return {'contract': 'contest-web-app-v1', 'version': 2, 'basis_hash': digest(basis),
            'title': project.get('title'), 'objective': objective, 'profile': profile,
            'workflow': workflow, 'formats': formats, 'requirements': proposal.get('requirements', []),
            'deliverables': proposal.get('deliverables', []), 'revisions': revisions,
            'contest': contest}


def plan_path(project_dir, contract):
    return project_dir / 'acceptance' / (contract['basis_hash'] + '.json')


def valid_cases(value):
    """Only accept literal, discriminating examples. No executable model-supplied tests."""
    if not isinstance(value, list) or not 2 <= len(value) <= 6:
        return False
    for item in value:
        if not isinstance(item, dict):
            return False
        if not all(isinstance(item.get(k), str) and 0 < len(item[k].strip()) <= limit
                   for k, limit in [('input', 4000), ('expected', 160)]):
            return False
        if item['expected'].casefold() in item['input'].casefold():
            return False
    return len({x['input'] for x in value}) == len(value) == len({x['expected'] for x in value})


def implementation_brief(project):
    contract = project_contract(project)
    interfaces = {
        'table-workbook': '提供 input[type=file]，导入后可在 #scenario-input 仅输入问题并执行；用 #export-btn 下载当前工作簿。导入后保留真实数据，不按关键词选择预设。',
        'paper-notes': '提供 input[type=file]。导入后显示原文和可点选的公式，为可点选原文公式添加 data-formula 标记，用 #scenario-input 输入验算请求；#export-btn 下载当前笔记。',
        'scenario': '提供可编辑的 #scenario-input、#run-action 与可读的 #result-panel。',
    }
    return '\n'.join([contract['workflow'], interfaces[contract['profile']],
                      '多格式导出请在真实下载入口标记 data-export-format=对应扩展名。',
                      '按已批准的目标、修订和赛事交付物实现。无法处理的输入返回具体原因，不使用默认样例替代。',
                      json.dumps({k: contract[k] for k in ('objective', 'requirements', 'deliverables', 'revisions')}, ensure_ascii=False)])
