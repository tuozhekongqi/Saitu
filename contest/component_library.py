"""Resolve the same portable, versioned modules for export and for staged HTTP development."""
import io
import json
from pathlib import Path
import zipfile

from .page_state import runtime_source
from .transaction_runtime import SOURCE
from .store import FlowError

VERSION = 2
FROZEN = frozenset('saitu_' + n + '.py' for n in
                   ('business','tx','domain','forms','state','auth','sql','engine','contract','app')) | {'saitu_panel.js'}
_HOME = Path(__file__).parent
_DOMAIN = '''
from saitu_business import Repository
from saitu_tx import transact

ENTITIES = {row["name"]: row for row in DESIGN["entities"]}


def repository(entity, *, filename=None):
    return Repository(ENTITIES[entity], transact, filename=filename)
'''


def modules(business, spec_hash):
    if business.get('version') not in (1, VERSION):
        raise FlowError('KIT_VERSION', '请用对应版本的组件库打开本项目。')
    design = business['design']
    files = {
        'saitu_business.py': (_HOME/'business_runtime.py').read_text(encoding='utf-8'),
        'saitu_forms.py': (_HOME/'form_runtime.py').read_text(encoding='utf-8'),
        'saitu_state.py': runtime_source(),
    }
    if business['version']==1:
        files['saitu_tx.py'] = SOURCE.replace('__STORE_ID__', spec_hash[:16])
        files['saitu_domain.py'] = 'DESIGN = ' + repr(design) + '\n' + _DOMAIN
    else:
        from .business_compiler import compile_schema
        design = json.loads(json.dumps(design,sort_keys=True,allow_nan=False))
        for path, source in {'auth':'auth_runtime', 'sql':'relational_runtime',
                             'engine':'command_runtime', 'contract':'api_contract'}.items():
            files['saitu_'+path+'.py'] = (_HOME/(source+'.py')).read_text(encoding='utf-8')
        files['saitu_domain.py'] = (
            'from saitu_engine import Application\nfrom saitu_sql import SQLiteStore\n\n'
            f'DESIGN = {design!r}\nTABLES = {compile_schema(design)!r}\nREVISION = {spec_hash!r}\n'
            'ENTITIES = {e["name"]:e for e in DESIGN["entities"]}\n\n'
            'def application(filename=None, **options):\n'
            '    return Application(SQLiteStore(DESIGN, TABLES, REVISION, filename, **options))\n')
    return files


def archive(project):
    prop = project['proposal']
    business = prop.get('business')
    if not business:
        raise FlowError('DESIGN_REQUIRED', '请先保存构想，生成业务设计。')
    files = modules(business, project['spec_hash'])
    if business['version']==2:
        from .api_contract import openapi
        files['saitu_panel.js'] = (_HOME/'panel_runtime.js').read_text(encoding='utf-8')
        files['saitu_app.py'] = (_HOME/'app_runtime.py').read_text(encoding='utf-8')
        files['openapi.json'] = json.dumps(openapi(business['design']),ensure_ascii=False,indent=2)
    summary = dict(business, spec_hash=project['spec_hash'], revision=project['revision'],
                   approved=project['phase']=='approved', objective=prop['description'])
    files['business.json'] = json.dumps(summary, ensure_ascii=False, indent=2)
    files['README.md'] = """# 赛途项目组件源码

使用 Python 3.12 或 3.13。business.json 是当前设计和版本，组件包供开发复用，尚需应用层实现业务和身份认证。

## 后端
用 from saitu_domain import ENTITIES, repository 载入实体和存储。repository(实体名, filename=独立数据文件) 返回存储对象。
create(编号, 字段字典, actor, allowed=角色列表) 写入初始记录。read(编号, actor, allowed=角色列表) 默认限本人读取，隐私列返回掩码。
list_page(actor, allowed=角色列表, offset=0, limit=50) 按归属过滤后分页，返回 items、total 和 offset，最多 200 条。
edit(编号, 修改字段字典, actor, 预期版本号, allowed=角色列表, states=可编辑状态列表) 默认限本人修改，禁止直接改状态和版本。
change(编号, 事件, actor, 预期版本号) 只允许设计中明确的角色和状态变化。需要限制记录归属时加入 guard=lambda row, actor: row["owner_id"] == actor["id"]。
上述入口都返回 HTTP 状态和字典。read、list_page 和 edit 仅在已核实跨用户权限时由服务端显式指定 own_only=False。
actor 必须由服务端已核实的会话构建，包含 id 和 role。不要信任请求中的身份。暴露数据前先做权限与记录范围检查。
复杂跨记录约束可在同一个 saitu_tx.transact(handler, write=True) 内使用 saitu_business 的 require、validated 和 advance。
只有返回 2xx 时才提交。持久部署请设置 SAITU_APP_DB 指向单独持久化文件，默认使用临时目录。
export_csv(字段列表, 已授权行列表, 列名列表) 限制导出列并遮蔽隐私字段。

## 页面
按顺序嵌入 saitu_state.STATE_SCRIPT 与 saitu_forms.FORM_SCRIPT，传入已审核接口。
createSaituState({readUrl,render,status}) 负责首次读取、写入、重新读取和错误提示。
mountSaituForm({form,fields,state,path,method,status}) 返回销毁函数。fields 使用实体字段结构，提交按钮由组件创建。
所有输入仍需由服务端校验。渲染数据时使用文本节点。不要把未经转义的用户内容插入 HTML 或脚本。
"""
    if business['version']==2:
        files['README.md'] = (_HOME.parent/'docs'/'KIT22.md').read_text(encoding='utf-8')
    # The ZIP redistributes Saitu runtime modules independently of this repository.
    for notice in ('LICENSE', 'NOTICE'):
        files[notice] = (_HOME.parent / notice).read_text(encoding='utf-8')
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w', compression=zipfile.ZIP_DEFLATED) as z:
        for name, contents in files.items():
            z.writestr(name, contents.encode())
    return buf.getvalue()
