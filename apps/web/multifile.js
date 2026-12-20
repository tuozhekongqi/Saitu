const $=id=>document.getElementById(id);
const pid=new URLSearchParams(location.search).get('project');
const path='/api/projects/'+encodeURIComponent(pid);
let token='', project=null, busy=false, reading=false;
let previewed=null, previewEpoch=0, builderAvailable=false;
const labels={prepared:'待审批合同',queued:'排队',running:'研发中',cancelling:'正在停止',cancelled:'已停止',blocked:'已阻断',ready:'待总审',accepted:'已总审'};
const stepLabels={preflight:'环境预检',develop_and_verify:'研发与独立验证',package:'证据打包',review:'提交前总审'};
const modelStages={implementation:'编写源码',component:'分文件实现',documentation:'编写运行说明',repair:'定向修复',repair_rewrite:'单文件修复',repair_lines:'按行修复'};
const workspaceOps={read:'读取',search:'搜索',write:'写入',replace:'局部修改',replace_lines:'按行修改',interface_hint:'检查接口',rollback:'回退',compile_failed:'语法检查',architecture:'规划模块',architecture_fallback:'使用分层方案'};
const modelPhases={connecting:'连接模型',waiting_headers:'等待响应',waiting_first_token:'等待首个 Token',streaming:'正在生成'};
const modelErrors={connect_timeout:'连接超时',connection_timeout:'连接超时',connection_failed:'连接中断',headers_timeout:'等待响应超时',first_token_timeout:'等待首个 Token 超时',stream_stalled:'流式生成停滞',total_timeout:'达到本次调用时限',truncated:'输出截断',invalid_json:'输出不是合法 JSON',service_unavailable:'模型服务暂不可用'};
function node(tag, text){const n=document.createElement(tag);n.textContent=text;return n;}
function say(s){$('notice-p0').textContent=s;}
async function request(url, body, timeout=12000){
 const opt=body===undefined?{}:{method:'POST',headers:{'Content-Type':'application/json','X-Contest-Token':token},body:JSON.stringify(body)};
 const res=await fetch(url,{...opt,signal:AbortSignal.timeout(timeout)});
 const data=await res.json(); if(!res.ok)throw Error(data.error?.message||'请求失败');return data;
}
async function action(url,body){if(busy)return;busy=true;try{await request(url,body);say('状态已更新。');}catch(e){say(e.message+'；请先刷新核对实际状态，不要盲目重试。');}finally{busy=false;document.activeElement?.blur();await refresh();}}
function button(text,fn){const b=node('button',text);b.type='button';b.className='btn';b.disabled=busy;b.addEventListener('click',fn);return b;}
function link(text,href){const a=node('a',text);a.href=href;a.className='btn';return a;}
function render(runs){
 const container=$('runs');const opened=new Set([...container.querySelectorAll('details[open]')].map(d=>d.dataset.run));const focused=document.activeElement; if(container.contains(focused)&&focused.tagName==='BUTTON'&&!busy)return;
 const cards=[];
 for(const r of runs){const section=node('section','');section.className='doc-section';section.append(node('h3',labels[r.state]+' · '+r.id.slice(0,8)),node('p',r.created+' · '+stepLabels[r.stage]),node('p','合同：'+r.contract_summary.case_count+' 个独立样本；'+r.contract_summary.holdout_count+' 个最终保留样本；最多 '+r.contract_summary.attempts+' 次；'+r.contract_summary.difficulty+' · '+({incremental:'增量编辑',workspace:'工作空间研发',direct:'单次生成',snapshot:'完整文件树',external:'外部候选验收',collaborative:'分工协作合并'}[r.contract_summary.strategy]||'完整文件树')+' · '+(r.contract_summary.task_type||'general')));
 const operations=r.workspace_activity?.actions||[];
 if(r.usage)section.append(node('p',r.usage.receipts+' 次调用回执 · '+r.usage.tokens+' Token · 已结算 '+r.usage.settled_usd.toFixed(6)+' USD'));
 if(r.stage_snapshot){
  const snapshot=r.stage_snapshot;
  const label=snapshot.stage==='trial' ? '第 '+snapshot.attempt+' 轮试改已保存 · 本轮已调用 '+snapshot.invocations.length+' 次' : '分阶段检查点';
  section.append(node('p',label+' · '+Object.keys(snapshot.manifest).join('、')));
 }
 if(r.pause_requested&&r.state==='running')section.append(node('p','已申请暂停，等待当前阶段写入检查点。'));
 if(operations.length)section.append(node('p','最近完成 · '+operations.map(a=>[workspaceOps[a.op]||a.op,a.path].filter(Boolean).join(' ')).join('、')));
 const activity=r.model_activity;
 if(activity?.kind==='model_progress'&&r.state==='running'){
  section.append(node('p',[modelStages[activity.stage],modelPhases[activity.phase],Math.floor(activity.elapsed_seconds)+' 秒'].filter(Boolean).join(' · ')));
 }else if(activity?.status==='failed'&&r.state==='blocked'){
  section.append(node('p','模型诊断 · '+(modelErrors[activity.failure_reason]||activity.failure_code)));
 }
 const detail=node('details','');detail.dataset.run=r.id;detail.open=opened.has(r.id);detail.append(node('summary','合同摘要与验收证据'),node('pre',JSON.stringify({contract:r.contract_summary,hash:r.basis,tasks:r.tasks,result:r.result},null,2)));detail.lastChild.style.whiteSpace='pre-wrap';section.append(detail);
 const parent=r.contract_summary.continued_from;
 if(parent)section.append(node('p','从 '+parent.run.slice(0,8)+' 的'+(parent.attempt?'第 '+parent.attempt+' 版':'起始版本')+' 继续'));
 const iterations=r.iteration_log?.length?r.iteration_log:r.result?.evidence?.iteration_log||[];
 if(iterations.length){
   section.append(node('h4','公开验收与返修记录'));
   for(const step of iterations){
     const decision=step.decision;
     const status=decision?.op==='rollback'?' · 回退到'+(decision.resume_attempt?'第 '+decision.resume_attempt+' 版':'起始版'):decision?.op==='advance'?' · 保留本版':'';
     section.append(node('p','第 '+step.attempt+' 版 · 通过 '+step.passed+' / '+r.contract_summary.case_count+' 项'+status));
     if(step.files.length)section.append(node('p','改动　'+[...new Set(step.files)].join('、')));
     const pending=[...new Set(step.pending.map(x=>(x.rules.join('、')||x.case)+'　'+x.source+(x.status==='unobserved'?'（未执行）':'')))];
     if(pending.length){
       const list=node('ul','');
       for(const text of pending)list.append(node('li',text));
       section.append(list);
     }
   }
 }
 if(r.error)section.append(node('p',r.error));
 if(r.successor)section.append(node('p','已继续研发 · '+r.successor.slice(0,8)));
 const base=path+'/multifile/'+r.id;const acts=node('div','');acts.className='acts';
 const current=r.revision===project.revision&&r.spec_hash===project.spec_hash&&project.phase==='approved';
 if(!current)section.append(node('p','历史版本：审批已变化，不可继续执行或交付。'));
 if(r.plan_managed&&r.state==='prepared')section.append(node('p','合同已绑定任务计划，等待前置任务完成后自动启动。'));
 if(current&&r.state==='prepared'&&!r.plan_managed)acts.append(button('批准合同并启动',()=>{if(confirm('确认该合同与独立验收条件，允许按项目预算研发？'))action(base+'/start',{basis:r.basis});}));
 if(current&&r.recovery_available)acts.append(button(r.recovery_needs_model?'按剩余预算继续生成':'恢复验收',()=>action(base+'/recover',{basis:r.basis,allow_model:r.recovery_needs_model===true})));
 if(current&&!r.plan_managed&&!r.successor&&r.state==='blocked'&&r.contract_summary.strategy==='workspace'&&Number.isInteger(r.result?.best_attempt)&&!r.result.holdout){
   const keep=r.result.best_attempt?'第 '+r.result.best_attempt+' 版':'起始版';
   acts.append(button('从'+keep+'继续改进',()=>{
     if(confirm('保留原验收条件，从'+keep+'继续，最多再生成 '+r.contract_summary.attempts+' 版。允许使用项目剩余预算？'))action(base+'/iterate',{basis:r.basis,allow_model:true});
   }));
 }
 if(current&&r.state==='running'&&r.contract_summary.strategy==='workspace'&&!r.pause_requested&&!r.plan_managed)acts.append(button('在检查点暂停',()=>action(base+'/pause',{})));
 if(['queued','running','prepared'].includes(r.state))acts.append(button('停止任务',()=>action(base+'/cancel',{})));
 if(current&&r.state==='ready'){acts.append(link('下载候选包进行总审',base+'/candidate'),button('确认已核对规则、功能与材料，批准本版',()=>{if(confirm('确认已核对候选包、赛事规则、创新性及未验证事项？'))action(base+'/accept',{archive_sha256:r.result.archive_sha256});}));}
 if(current&&r.state==='accepted'){acts.append(link('下载已审核交付包',base+'/package'));if(r.active_release){section.append(node('p','当前选定交付版本'));acts.append(button('归档到经验库',()=>action('/api/advanced/archive',{project_id:pid,run_id:r.id})));}else acts.append(button('切换至此已审核版本',()=>{if(confirm('恢复此已审核交付版本？原版本历史将保留。'))action(base+'/accept',{archive_sha256:r.result.archive_sha256});}));}
 section.append(acts);cards.push(section);}
 if(!cards.length)cards.push(node('p','暂无研发合同。'));
 container.replaceChildren(...cards);
}
async function refresh(){
 if(reading)return;
 reading=true;
 try{
  const [current,data,unified]=await Promise.all([request(path),request(path+'/multifile'),request(path+'/unified')]);
  project=current;
  $('project-name').textContent=project.title;
  const phase = project.phase==='approved'?'已批准方案':project.phase==='draft'?'待立项审核':'请返回主项目查看进度';
  $('project-state').textContent=phase+' · 项目上限 '+project.budget_limit+' USD · 保守剩余 '+unified.budget.conservative_remaining_usd.toFixed(4)+' USD';
  $('project-guide').textContent=(project.phase==='approved'?'请核对生成依据与接口，再保存研发合同。':'请先在主项目批准方案。')+
    '测试输入和预期结果仅由验收端使用。'+(project.rules_outdated?'赛事资料已变更，请先返回项目重新核对。':'');
  builderAvailable=!busy&&project.phase==='approved'&&!project.rules_outdated&&!data.runs.some(r=>['queued','running','cancelling'].includes(r.state));
  syncBuilder();render(data.runs);
 }catch(e){
  builderAvailable=false;
  syncBuilder();
  say('暂时无法刷新研发状态。'+e.message);
 }finally{reading=false;}
}
function syncBuilder(){
 $('prepare-btn').disabled=!builderAvailable;
 $('builder-preview').disabled=!builderAvailable;
 $('draft-local').disabled=!builderAvailable||busy;
 $('builder-save').disabled=!builderAvailable||!previewed||previewed.revision!==project?.revision;
}
$('contract-builder').addEventListener('input',()=>{
 previewEpoch++;previewed=null;syncBuilder();$('builder-summary').textContent='';
 $('draft-details').hidden=true;
});
$('draft-local').addEventListener('click',async ()=>{
 const image=$('builder-image').value.trim();
 if(!builderAvailable||busy||!project||!$('builder-image').reportValidity())return;
 const revision=project.revision,epoch=++previewEpoch;
 busy=true;previewed=null;builderAvailable=false;syncBuilder();
 $('draft-details').hidden=true;$('builder-summary').textContent='模型正在起草合同…';
 try{
  const draft=await request(path+'/multifile/draft',{revision,image,allow_paid:$('allow-paid-draft').checked},195000);
  if(epoch!==previewEpoch||revision!==project.revision)return;
  const details=$('draft-details');details.hidden=false;details.open=true;
  $('draft-content').textContent=JSON.stringify({接口定义:draft.analysis.api,验收依据:draft.analysis.criteria,研发步骤:draft.analysis.development_steps,
   建议默认值:draft.analysis.defaults,待决策:draft.analysis.open_questions,公开样本:draft.contract.cases,
   保留样本:draft.contract.holdout_cases,样本依据:draft.analysis.case_sources},null,2);
  if(draft.analysis.open_questions.length){
   $('builder-summary').textContent='草案有待决策项，请更新项目需求后重新审核。';
  }else{
   previewed={revision,contract:draft.contract,draft_id:draft.draft_id};
   $('builder-summary').textContent='请核对原文依据、样本与预期结果，再保存合同。';
  }
 }catch(error){if(epoch===previewEpoch)$('builder-summary').textContent=error.message;}
 finally{busy=false;await refresh();}
});
$('contract-builder').addEventListener('submit',async event=>{
 event.preventDefault();
 if(!builderAvailable||!project)return;
 const epoch=++previewEpoch;
 const revision=project.revision;
 previewed=null;syncBuilder();
 const contract={
  image:$('builder-image').value.trim(),
  argv:['python',$('builder-file').value.trim()],
  attempts:Number($('builder-limit').value),
  protocol:'json',strategy:'workspace',
  cases:[{id:'public',input:$('builder-input').value,expected:$('builder-expect').value}],
  holdout_cases:[{id:'holdout',input:$('builder-held-input').value,expected:$('builder-held-expect').value}]
 };
 $('builder-summary').textContent='正在校验…';
 try{
  const info=await request(path+'/multifile/preview',{contract});
  if(epoch!==previewEpoch||revision!==project.revision)return;
  previewed={revision,contract};
  $('builder-summary').textContent=`入口 ${info.entrypoint.join(' ')}，公开 ${info.public_cases} 项，保留 ${info.holdout_cases} 项，最多 ${info.attempts} 次。`;
 }catch(error){
  if(epoch===previewEpoch)$('builder-summary').textContent=error.message;
 }finally{syncBuilder();}
});
$('builder-save').addEventListener('click',async ()=>{
 if(!previewed||busy||!builderAvailable||previewed.revision!==project?.revision)return;
 const checked=previewed;
 previewed=null;syncBuilder();
 await action(path+'/multifile',checked);
});
$('prepare').addEventListener('submit',async e=>{e.preventDefault();if(busy||!project)return;const f=$('contract-file').files[0];if(!f||f.size>1000000){say('请选择 1 MB 以内的 JSON 合同。');return;}try{const contract=JSON.parse(await f.text());await action(path+'/multifile',{revision:project.revision,contract});}catch(e){say(e.message);}});
$('refresh').addEventListener('click',refresh);
(async()=>{
 try{
  const data=await request('/api/bootstrap');
  token=data.token;
  if(!/^[a-f0-9-]{36}$/.test(pid||'')){
   $('project-name').textContent='选择研发项目';
   say('请选择已有项目，或返回工作台新建。');
   const menu=node('div','');
   menu.className='acts';
   for(const p of data.projects) menu.append(link(p.title,'/multifile?project='+encodeURIComponent(p.id)));
   $('project-name').after(menu);
   $('contract-builder').hidden=true;
   return;
  }
  $('back').href='/#'+encodeURIComponent(pid);
  $('schedule-link').href='/engineering?project='+encodeURIComponent(pid);
  const runner=data.runner||{};
  if(runner.image)$('builder-image').value=runner.image;
  $('runner-hint').textContent=(!runner.docker?'当前服务端未检测到 Docker 命令，执行前需安装并启动 Docker。':'')+
    (runner.image?'已预填运行环境配置的固定镜像。':'填写本机已有镜像的完整摘要。可用 SAITU_RUNNER_IMAGE 预设，赛途不会自动下载。');
  await refresh();setInterval(refresh,3000);
 }catch(e){say(e.message);}
})();
