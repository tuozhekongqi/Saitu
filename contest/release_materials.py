"""Evidence-bound review materials for multi-file releases."""
from pathlib import Path
from .materials import build_submission_materials
from .office_materials import export_office
from .store import encoded

def build(project,run,evidence,root):
    root=Path(root);root.mkdir(exist_ok=False)
    validation={'checks':[]}
    for group in ('acceptance','holdout','review'):
        for c in (evidence.get(group) or {}).get('checks',[]):
            name=str(c.get('id',c.get('name','check')))
            validation['checks'].append({'name':group+':'+name,'detail':group+' / '+name,'passed':c.get('passed') is True})
    validation['review_items']=list((project.get('proposal') or {}).get('requirements') or [])
    validation['requirement_trace']=evidence.get('requirement_trace', [])
    for filename,(_,content) in build_submission_materials(project,run,validation).items():
        # P0 archive has evidence.json at root, not legacy path.
        (root/filename).write_text(content.replace('evidence/validation.json','evidence.json'),encoding='utf-8')
    (root/'TECHNICAL_REPORT.md').write_text('# 技术验证报告\n\n规格：'+str(evidence['spec_hash'])+'\n\n'+ '\n'.join(f"- {c['detail']}: {'通过' if c['passed'] else '失败'}" for c in validation['checks'])+'\n\n适用边界：'+ '；'.join(evidence['limitations']),encoding='utf-8')
    prompts=['请根据 README 复现一项核心功能，并展示实际输入输出。','如何证明验收样本独立于研发模型？','如何解释当前方案与同类作品的差异？请提供可追溯来源。','哪些功能尚未验证？如何补充证据？','展示预算与研发记录，并说明本人实际贡献。']
    (root/'DEFENSE.md').write_text('# 模拟答辩问题（待本人练习）\n\n'+'\n'.join(f'{i+1}. {q}' for i,q in enumerate(prompts))+'\n\n答案须基于同版源码、真实实验与已核验资料，不预填虚构指标。',encoding='utf-8')
    status={'office':'not available'}
    try:
        export_office(project,run,validation,root,evidence_path="evidence.json");status={'office':'editable drafts generated'}
    except ImportError:pass
    return status
