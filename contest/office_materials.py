"""Editable evidence-linked drafts. No invented metrics or video."""
from pathlib import Path
from .materials import build_submission_materials

def export_office(project, aid, report, output, *, evidence_path="evidence/validation.json"):
    from docx import Document
    from docx.shared import Pt, Inches
    from pptx import Presentation
    from pptx.util import Inches as PI, Pt as PP
    from pptx.dml.color import RGBColor
    out=Path(output); out.mkdir(parents=True,exist_ok=True)
    materials=build_submission_materials(project,aid,report)
    doc=Document(); section=doc.sections[0]; section.top_margin=section.bottom_margin=Inches(.85)
    normal=doc.styles['Normal']; normal.font.name='Microsoft YaHei'; normal.font.size=Pt(11)
    for filename in ('PROPOSAL.md','AI_DISCLOSURE.md','SUBMISSION_CHECKLIST.md'):
        if filename!='PROPOSAL.md': doc.add_page_break()
        for line in materials[filename][1].replace("evidence/validation.json",evidence_path).splitlines():
            if line.startswith('# '): doc.add_heading(line[2:],0)
            elif line.startswith('## '): doc.add_heading(line[3:],1)
            elif line.strip(): doc.add_paragraph(line)
    doc.save(out/'PROPOSAL.docx')
    prs=Presentation(); prs.slide_width=PI(13.333); prs.slide_height=PI(7.5)
    title=str(project.get('title','作品')); prop=project.get('proposal') or {}; checks=report.get('checks') or []
    passed=[str(x.get('detail','')) for x in checks if x.get('passed') is True]; failed=[str(x.get('detail','')) for x in checks if x.get('passed') is not True]
    slides=[('作品与立项目标',[title, str(prop.get('description','待补充'))]),('赛题依据',[str((prop.get('contest') or {}).get('title', '独立命题')),str((prop.get('contest') or {}).get('source_url','待确认'))]),('核心需求',[str(x) for x in prop.get('requirements',[])][:5] or ['待逐项核验']),('实测证据',[f'通过 {len(passed)}/{len(checks)} 项']+passed[:4]),('风险与待验证',failed[:4] or ['尚需真实用户试用及赛事要求复核']),('复现与版本',[f'研发尝试：{aid}',f'规格：{project.get("spec_hash","未记录")}', '详细证据见 '+evidence_path]),('答辩与交付',['现场操作真实作品；替换输入并核对输出。','提交前核对官方模板、作者分工与 AI 使用披露。'])]
    plan = prop.get('plan') or {}
    if plan.get('rules'):
        slides.insert(3, ('评委现场演示', [r['demo'] for r in plan['rules'][:4]]))
        slides[4] = ('同版验证与待补证据', [f'工程检查 {len(passed)}/{len(checks)} 项通过', *passed[:2],
                    '另行展示同一任务的原有做法、本版结果与用户反馈。'])
        slides[-1] = ('赛项交付与答辩', (plan.get('questions', []) + list(prop.get('deliverables', [])))[:5])
    for head, lines in slides:
        slide=prs.slides.add_slide(prs.slide_layouts[6]); bg=slide.background.fill;bg.solid();bg.fore_color.rgb=RGBColor(246,248,250)
        box=slide.shapes.add_textbox(PI(.75),PI(.65),PI(11.8),PI(.8)); p=box.text_frame.paragraphs[0];p.text=head;p.font.size=PP(34);p.font.bold=True;p.font.color.rgb=RGBColor(24,48,76)
        body=slide.shapes.add_textbox(PI(.8),PI(1.7),PI(11.6),PI(5));tf=body.text_frame;tf.word_wrap=True
        for i,line in enumerate(lines):
            p=tf.paragraphs[0] if i==0 else tf.add_paragraph();p.text=line[:180]+('…（见完整申报书）' if len(line)>180 else '');p.font.size=PP(21);p.space_after=PP(18);p.font.color.rgb=RGBColor(35,45,55)
    prs.save(out/'PITCH.pptx')
    return [('PROPOSAL.docx','可编辑申报书初稿'),('PITCH.pptx','可编辑答辩稿')]
