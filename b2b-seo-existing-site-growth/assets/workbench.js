'use strict';

const navGroups = {
  '开始': {overview:'项目总览', scope:'本轮资料与范围'},
  '网站页面规划': {planning:'网站页面规划总表', inventory:'现有网站架构树', existing:'现有页面优化', commercial:'新增商业页面', content:'博客及内容建设'},
  '关键词研究': {effective:'整理后词库', groups:'需求组及意图覆盖', gaps:'竞品差距', research:'研究与归档'},
  '审核与执行': {questions:'企业待确认', history:'历史 URL 保护', schedule:'SEO 执行排期', handoff:'给 Codex 的任务'}
};
const names = Object.assign({}, ...Object.values(navGroups));
const terms = {pending:'待审核', hold:'暂缓', keep:'保留原页', module:'页内承接', optimize:'原址优化',
  research:'提交条件复核', reject:'本轮不建', approve:'同意准备草案', confirmed:'可供', partial:'部分可供', unavailable:'不供',
  keyword_scope:'计入词库', evidence:'辅助证据',
  reuse:'复用', update:'原址优化', section:'页内承接', new_content:'新增内容', update_content:'更新文章',
  business_confirmation:'企业待确认', conditional_commercial:'条件商业候选', new_commercial:'新增商页',
  reserve:'低优先级储备', exclude:'范围外', full:'已覆盖', partial_coverage:'部分覆盖', none:'尚未覆盖',
  primary:'主词', supporting:'辅助词', core:'主营', adjacent:'相邻业务', undetermined:'待确认', out_of_scope:'范围外',
  semantic:'已作语义判断', reviewed_rule:'经规则复核', intent_research:'意图待研', excluded:'已排除', unanalyzed:'尚未分析',
  reposition:'重新定位', category:'产品类目', category_overview:'产品总览', article:'文章', application:'应用页',
  home:'首页', product:'产品详情', inquiry:'询价及服务', company:'企业介绍', unreviewed:'尚未分析'};
const status = document.querySelector('#save-state');
const view = document.querySelector('#view');
const nav = document.querySelector('#nav');
let data;
let state;
let libraryPromise;

function el(tag, content, cls) {
  const n=document.createElement(tag);
  if (content !== undefined) n.textContent=content;
  if (cls) n.className=cls;
  return n;
}
function link(text, url, cls) {
  const a=el('a',text,cls);
  if (/^(?:https?:\/\/|[a-z][a-z0-9-]*\.(?:csv|json|jsonl)$|#|\/api\/(?:tasks|business|page-planning\.csv)$)/i.test(url)) a.href=url;
  if (/^https?:/i.test(url)){a.target='_blank';a.rel='noopener';}
  return a;
}
function text(value) {return value == null || value === '' ? '—' : (Object.hasOwn(terms,value) ? terms[value] : value);}
function detail(label, content) {const n=el('details');n.append(el('summary',label),content);return n;}
function panel(label,value) {const box=el('div',undefined,'metric');box.append(el('strong',value),el('span',label));return box;}
function table(rows, columns) {
  const outer=el('div',undefined,'table-box'), grid=el('table'), head=el('thead'), body=el('tbody'), line=el('tr');
  columns.forEach(([,label])=>line.append(el('th',label)));head.append(line);
  for (const row of rows) {
    const tr=el('tr');
    for(const [key,label] of columns){
      const v=row[key],cell=el('td');
      cell.dataset.label=label;
      if(typeof v==='string'&&/^https?:\/\//i.test(v)) cell.append(link(v,v)); else cell.textContent=text(v);
      tr.append(cell);
    }
    body.append(tr);
  }
  if(!rows.length){const row=el('tr');const cell=el('td','没有匹配记录');cell.colSpan=columns.length;row.append(cell);body.append(row);}
  grid.append(head,body);outer.append(grid);return outer;
}
function searchable(rows, render, filterOptions=[]){
  const bar=el('div',undefined,'toolbar'), input=el('input'), filter=el('select'), list=el('div'), pageBar=el('div',undefined,'pagination');
  input.type='search';input.placeholder='搜索标题、网址或关键词';input.setAttribute('aria-label','搜索当前视图');bar.append(input);
  filter.setAttribute('aria-label','处理方式筛选');filter.append(new Option('全部处理方式',''));
  for(const o of filterOptions) filter.append(new Option(text(o),o));
  if(filterOptions.length)bar.append(filter);
  const prev=el('button','上一页'), next=el('button','下一页'), count=el('span');
  let page=0;
  function draw(){
    const query=input.value.trim().toLowerCase(), chosen=filter.value;
    const matches=rows.filter(r=>(!chosen || (state.choices[r.id]?.decision || 'pending')===chosen) &&
      (!query || JSON.stringify(r).toLowerCase().includes(query)));
    list.replaceChildren(render(matches.slice(page*18,(page+1)*18)));
    count.textContent=matches.length+' 条 · 第 '+(page+1)+' / '+Math.max(1,Math.ceil(matches.length/18))+' 页';
    prev.disabled=!page;next.disabled=(page+1)*18>=matches.length;
  }
  input.addEventListener('input',()=>{page=0;draw();});filter.addEventListener('change',()=>{page=0;draw();});
  prev.onclick=()=>{page--;draw();};next.onclick=()=>{page++;draw();};
  pageBar.append(prev,count,next);draw();return [bar,list,pageBar];
}
function list(cards, renderer){
  const area=el('div');for(const row of cards)area.append(renderer(row));
  if(!cards.length)area.append(el('p','没有匹配记录。','subtle'));return area;
}
function briefing(g) {
  const area=el('div');
  for(const [key,label] of [['buyer_need','买家需求'],['module_name','拟承接模块'],['module_content','模块内容'],['next_action','建议实施'],['remaining_need','尚缺覆盖'],
      ['required_materials','所需证据'],['independent_value','独立价值'],['decision_reason','判断依据'],['page_evidence','现页依据'],
      ['delivery_check','验收要点']]) if(g[key]) area.append(el('p',label+' · '+g[key]));
  const words=el('ul',undefined,'scroll');for(const [id,word] of g.words) words.append(el('li',word+' · '+id));
  area.append(detail('查看 '+g.words.length+' 个关键词',words));
  if(g.peers.length) {
    const peers=el('ul');for(const [u,why] of g.peers){const row=el('li');row.append(link(u,u),el('p',why));peers.append(row);}
    area.append(detail('竞品页面依据',peers));
  }
  return area;
}
const existingOptions=['pending','optimize','module','keep','hold','reposition'];
const candidateOptions=['pending','research','reject','approve'];
const businessOptions=['pending','confirmed','partial','unavailable'];

function editor(id, options, canDate, canNote=false){
  const form=el('form',undefined,'tools'), select=el('select'), date=el('input'), note=el('textarea');
  const prior=state.choices[id] || {};
  select.setAttribute('aria-label','处理方式');
  for(const option of options)select.append(new Option(text(option),option));
  select.value=prior.decision || 'pending';
  date.type='date';date.setAttribute('aria-label','排期日期');date.value=prior.date || '';
  note.setAttribute('aria-label','事实依据或备注');note.maxLength=2000;note.placeholder=canNote?'供应型号、规格、限制或否定依据':'可选备注';
  note.value=prior.note || '';
  const save=el('button','保存');save.type='submit';
  const msg=el('span',undefined,'subtle');
  form.append(select);
  if(canDate)form.append(date);
  if(canNote)form.append(note);
  form.append(save,msg);
  function dateState(){date.disabled=!['optimize','module','approve','reposition'].includes(select.value);if(date.disabled)date.value='';}
  select.onchange=dateState;dateState();
  form.onsubmit=async event=>{
    event.preventDefault();save.disabled=true;msg.textContent='保存中';
    try{
      const result=await fetch('/api/state',{method:'POST',headers:{'Content-Type':'application/json','X-Growth-Token':state.token},
        body:JSON.stringify({id,decision:select.value,date:date.disabled?'':date.value,note:note.value,version:state.version})});
      const payload=await result.json();
      if(!result.ok)throw new Error(payload.error);
      state=payload;
      msg.textContent='已保存'+(date.value?' · '+date.value:'');
      status.textContent='已保存 '+Object.keys(state.choices).length+' 项';
      for(const n of view.querySelectorAll('[data-saved-id]'))if(n.dataset.savedId===id) {
        n.textContent=n.dataset.field==='date'?(date.value||'—'):text(select.value);
      }
    }catch(err){msg.textContent=err.message;}finally{save.disabled=false;}
  };
  return form;
}
function pageCard(p){
  const area=el('article',undefined,'row'), top=el('div',undefined,'row-top');
  top.append(el('span',p.title,'row-title'),el('span',text(p.action),'tag'));
  area.append(top,link(p.url,p.url,'url'));
  if(p.protection)area.append(el('p','保留现有 URL · '+p.protection,'subtle'));
  const descriptions=el('div');
  descriptions.append(el('p','页号 · '+p.id,'subtle'));
  for(const g of p.groups)descriptions.append(el('h3',g.title),briefing(g));
  area.append(detail('展开 '+p.groups.length+' 项规划和关键词',descriptions),editor(p.id,existingOptions,true));
  return area;
}
function candidateCard(g){
  const hold=g.action==='conditional_commercial'||g.blocked||!g.ready_evidence;
  const area=el('article',undefined,'row'), top=el('div',undefined,'row-top');
  top.append(el('span',g.title,'row-title'),el('span',hold?'条件待核':'待审核','tag'));
  area.append(top,el('p',g.candidate_url,'url'),detail('展开建页依据及关键词',briefing(g)));
  if(hold)area.append(el('p','供货或独立页面证据补齐后，由 Codex 重跑本版复核。','notice'));
  area.append(editor(g.id,hold?candidateOptions.slice(0,3):candidateOptions,true));return area;
}
function selector(label, options){
  const control=el('select'); control.setAttribute('aria-label',label);
  for(const [id,name] of options)control.append(new Option(name,id));
  return control;
}
function pagesOverview(){
  const bar=el('div',undefined,'toolbar'), query=el('input'), results=el('div'), count=el('span'), pages=el('div',undefined,'pagination');
  query.type='search';query.placeholder='搜索页面、主词或 URL';query.setAttribute('aria-label','搜索页面总表');
  const filter=selector('页面规划筛选',[
    ['all','全部规划页面'],['commercial','现有商业页面'],['keep','建议保留页面'],['optimize','原址优化页面'],
    ['reposition','重新定位页面'],['new','新增商业页面'],['blog','已有博客'],['guide','新增博客及指南'],
    ['conditional','条件待核页面'],['ready','已审核待执行页面'],['done','已完成优化页面']
  ]);
  const prev=el('button','上一页'), next=el('button','下一页');let index=0;
  bar.append(query,filter);pages.append(prev,count,next);
  const commercialTypes=new Set(['home','company','product','category','category_overview','application','application_hub',
    'capability','inquiry','service','solution','landing']);
  const planned=(p,key)=>{
    const chosen=state.choices[p.id]?.decision;
    if(key==='all')return true;
    if(key==='commercial')return p.plan_kind==='existing' && commercialTypes.has(p.type);
    if(key==='keep')return p.plan_kind==='existing' && (chosen==='keep' || (!chosen && p.action==='reuse'));
    if(key==='optimize')return p.plan_kind==='existing' && (['optimize','module'].includes(chosen) || (!chosen && ['update','update_content'].includes(p.action)));
    if(key==='reposition')return chosen==='reposition';
    if(key==='new')return p.plan_kind==='candidate' && p.action!=='new_content';
    if(key==='blog')return p.plan_kind==='existing' && p.type==='article';
    if(key==='guide')return p.action==='new_content';
    if(key==='conditional')return p.action==='conditional_commercial';
    if(key==='ready')return state.optimization?.[p.id]?.queued ?? (['optimize','module','approve','reposition'].includes(chosen) && !p.receipts.length);
    return (state.optimization?.[p.id]?.history_count ?? p.receipts.length)>0;
  };
  function detailFor(p){
    const area=el('div');
    area.append(el('p','内部编号 · '+p.id+(p.parent_id?' · 父级 '+p.parent_id:''),'subtle'));
    if(p.role)area.append(el('p','页面 SEO 职责 · '+p.role));
    area.append(el('p','网站状态 · '+p.current_status));
    if(p.reason)area.append(el('p',p.reason));
    for(const [label, values] of [['辅助词',p.secondary],['搜索意图',p.search_intents||[]],
      ['SEO 优化方向',p.optimization||[]],
      ['实际优化记录',p.receipts.map(x=>x.recorded_at+' · '+x.evidence)]])
      if(values.length)area.append(el('p',label+' · '+values.join('、')));
    if(p.performance)area.append(el('p','表现 · '+p.performance));
    for(const group of p.groups)area.append(detail(group.title,briefing(group)));
    const hold=p.action==='conditional_commercial'||p.blocked||!p.ready_evidence;
    area.append(editor(p.id,p.plan_kind==='candidate'?(hold?candidateOptions.slice(0,3):candidateOptions):(p.groups.length?existingOptions:['pending','keep','hold']),true));
    return area;
  }
  function reload(){
    const q=query.value.trim().toLowerCase();
    const match=data.plans.filter(p=>planned(p,filter.value)&&(!q||[p.title,p.url,p.candidate_url,p.id,...p.primary,...p.secondary].join(' ').toLowerCase().includes(q)));
    const box=el('div',undefined,'table-box'), grid=el('table'), thead=el('thead'), tbody=el('tbody'), header=el('tr');
    const labels=['页面','页型及父级','当前或建议 URL','主词 / 词数','建议与审核','排期','优先级及保护'];
    for(const x of labels)header.append(el('th',x));
    thead.append(header);
    for(const p of match.slice(index*18,(index+1)*18)){
      const tr=el('tr');
      const choice=state.choices[p.id]||{};
      const cells=[detail(p.title,detailFor(p)),el('span',[text(p.type),p.parent_name].filter(Boolean).join(' · ')),
        p.url?link(p.url,p.url,'url'):el('span',p.candidate_url||'—','url'),
        el('span',(p.primary.join('、')||'—')+' / '+p.keyword_count),el('span',choice.decision?text(choice.decision):text(p.action)+' · 待审核'),
        el('span',choice.date||'—'),el('span',([...p.priorities].sort()[0]||'—')+' · '+(p.protection||'—'))];
      cells[4].dataset.savedId=p.id;cells[5].dataset.savedId=p.id;cells[5].dataset.field='date';
      for(const [i,x] of cells.entries()){const td=el('td');td.dataset.label=labels[i];td.append(x);tr.append(td);}
      tbody.append(tr);
    }
    grid.append(thead,tbody);box.append(grid);results.replaceChildren(box);
    count.textContent=match.length+' 条 · 第 '+(index+1)+' / '+Math.max(1,Math.ceil(match.length/18))+' 页';
    prev.disabled=!index;next.disabled=(index+1)*18>=match.length;
  }
  query.oninput=()=>{index=0;reload();};filter.onchange=query.oninput;
  prev.onclick=()=>{index--;reload();};next.onclick=()=>{index++;reload();};
  view.append(bar,results,pages,downloads([['导出当前页面总表','/api/page-planning.csv']]));reload();
}
async function organizedLibrary(){
  const placeholder=el('p','正在读取全量词库。','subtle');view.append(placeholder);
  const load=libraryPromise||=(fetch('keyword-library.json').then(x=>x.json()));
  let rows;
  try{rows=await load;}catch(error){placeholder.textContent='词库读取失败，请重新打开工作台。';libraryPromise=null;return;}
  if(!placeholder.isConnected)return;
  placeholder.remove();
  const filters={
    effective:['有效关键词',r=>r.effective], all:['全部关键词',()=>true],
    existing:['现有页面承接词',r=>['update','reuse','section','update_content'].includes(r.action)],
    commercial:['新增商业页面候选词',r=>['new_commercial','conditional_commercial'].includes(r.action)],
    content:['博客及内容关键词',r=>['new_content','update_content'].includes(r.action)],
    section:['页内模块承接词',r=>r.action==='section'],
    business:['企业业务待确认词',r=>r.action==='business_confirmation'],
    research:['搜索意图待研究词',r=>r.state==='intent_research'],exclude:['排除词',r=>r.action==='exclude'],
    reserve:['储备词',r=>r.action==='reserve'],unanalyzed:['尚未分析词',r=>r.state==='unanalyzed']
  };
  const type=selector('整理后词库筛选',Object.entries(filters).map(([id,[label]])=>[id,label]));
  const gr=selector('需求组筛选',[['','所有需求组'],...Array.from(new Map(rows.map(r=>[r.group_id,r.group_title]))).filter(([id])=>id)]);
  const pg=selector('目标页面筛选',[['','所有目标页面'],...Array.from(new Map(rows.filter(r=>r.target_url).map(r=>[r.target_url,r.target_page_name||r.target_url])))]);
  const sort=selector('词库排序',[['','原顺序'],['volume-desc','搜索量从高到低'],['volume-asc','搜索量从低到高'],['kd-desc','KD 从高到低'],['kd-asc','KD 从低到高']]);
  const q=el('input');q.type='search';q.setAttribute('aria-label','搜索关键词');q.placeholder='关键词、来源或需求组';
  const bar=el('div',undefined,'toolbar'), results=el('div'), paging=el('div',undefined,'pagination');
  const prev=el('button','上一页'), next=el('button','下一页'), count=el('span'), csv=el('button','导出筛选 CSV'), xlsx=el('button','导出筛选 Excel'), exportStatus=el('span');
  paging.append(prev,count,next);bar.append(q,type,gr,pg,sort,csv,xlsx,exportStatus);
  let pos=0, active=[];
  const needleRows=rows.map(r=>[r,[r.keyword,r.group_title,r.group_english,r.target_page_name,r.target_url,...r.source_refs].join(' ').toLowerCase()]);
  function redraw(){
    const needle=q.value.trim().toLowerCase();
    active=needleRows.filter(([r,key])=>filters[type.value][1](r)&&(!gr.value||r.group_id===gr.value)&&(!pg.value||r.target_url===pg.value)&&(!needle||key.includes(needle))).map(x=>x[0]);
    if(sort.value){
      const [k,d]=sort.value.split('-'), direction=d==='desc'?-1:1;
      active.sort((a,b)=>(a[k]==null)-(b[k]==null)||direction*((a[k]??0)-(b[k]??0)));
    }
    const box=el('div',undefined,'table-box'), grid=el('table'), head=el('thead'), h=el('tr'), tableBody=el('tbody');
    const columns=[['keyword','关键词'],['group_title','需求组'],['intent','意图'],['action','去向'],['target_page_name','承接页面'],['volume','量'],['kd','KD'],['cpc','CPC']];
    for(const [,label] of columns)h.append(el('th',label));head.append(h);
    for(const r of active.slice(pos*24,(pos+1)*24)){
      const tr=el('tr');
      for(const [key,label] of columns){
        const td=el('td');td.dataset.label=label;
        if(key==='keyword'){
          const area=el('div');
          for(const [name,value] of [['中文需求组',r.group_title],['英文核心主题',r.group_english],['业务相关性',text(r.fit)],['词角色',text(r.keyword_role)],
             ['模块',r.module_name],['分析状态',text(r.state)],['证据',r.semantic_evidence],['理由',r.reason],
             ['竞品证据复核',r.archive_review_reason],['归档复核依据',r.archive_review_evidence],
             ['来源及范围',r.source_refs.join('、')+' · '+r.market+'/'+r.language],
             ['原始文件',r.source_files.join('、')],['内部编号',r.keyword_id+' / '+r.group_id+(r.module_id?' / '+r.module_id:'')]]) if(value)area.append(el('p',name+' · '+value));
          for(const peer of r.competitor_roles)area.append(link(peer.url,peer.url),el('p',peer.evidence));
          td.append(detail(r.keyword,area));
        }else if(key==='target_page_name'&&r.target_url)td.append(link(r.target_page_name||r.target_url,r.target_url));
        else td.textContent=text(r[key]);
        tr.append(td);
      }
      tableBody.append(tr);
    }
    grid.append(head,tableBody);box.append(grid);results.replaceChildren(box);
    count.textContent=active.length+' 条 · 第 '+(pos+1)+' / '+Math.max(1,Math.ceil(active.length/24))+' 页';
    prev.disabled=!pos;next.disabled=(pos+1)*24>=active.length;
  }
  async function saveExport(kind){
    const res=await fetch('/api/library',{method:'POST',headers:{'Content-Type':'application/json','X-Growth-Token':state.token},
      body:JSON.stringify({ids:active.map(x=>x.keyword_id),kind})});
    if(!res.ok){exportStatus.textContent='导出失败，重新打开工作台后再试。';return;}
    const blob=URL.createObjectURL(await res.blob()), a=el('a');a.href=blob;a.download='整理后词库.'+kind;a.click();
    setTimeout(()=>URL.revokeObjectURL(blob),2000);
    exportStatus.textContent='已导出 '+active.length+' 条';
  }
  q.oninput=()=>{pos=0;redraw();};
  for(const input of [type,gr,pg,sort])input.onchange=q.oninput;
  prev.onclick=()=>{pos--;redraw();};next.onclick=()=>{pos++;redraw();};
  csv.onclick=()=>saveExport('csv');xlsx.onclick=()=>saveExport('xlsx');
  view.append(bar,results,paging);redraw();
}
function tree(items) {
  const parent=new Map(), visited=new Set();
  for(const p of items){if(!parent.has(p.parent_id))parent.set(p.parent_id,[]);parent.get(p.parent_id).push(p);}
  function append(nodes, target) {
    for(const p of nodes) {
      if(visited.has(p.id))continue;
      visited.add(p.id);
      const li=el('li');li.append(link(p.title,p.url),el('span',' · '+p.id,'subtle'));target.append(li);
      const children=parent.get(p.id);
      if(children){const sub=el('ul');append(children,sub);if(sub.children.length)li.append(sub);}
    }
  }
  const ul=el('ul',undefined,'tree');append(parent.get('')||[],ul);append(items,ul);return ul;
}
function downloads(items){const box=el('div',undefined,'actions');for(const [label,file] of items)box.append(link(label,file));return box;}

function draw(){
  const hash=location.hash.slice(1), key=Object.hasOwn(names,hash)?hash:'overview';
  for(const a of nav.querySelectorAll('a'))a.setAttribute('aria-current',a.hash==='#'+key?'page':'false');
  view.replaceChildren(el('h2',names[key]));
  const s=data.summary;
  const existing=data.plans.filter(p=>p.plan_kind==='existing' && p.groups.length && p.type!=='article');
  const content=data.plans.filter(p=>p.plan_kind==='existing' && p.groups.length && p.type==='article');
  const commercial=data.plans.filter(p=>p.plan_kind==='candidate' && p.action!=='new_content');
  const newContent=data.plans.filter(p=>p.plan_kind==='candidate' && p.action==='new_content');
  if(key==='overview'){
    const metrics=el('div',undefined,'metrics');
    metrics.append(panel('本轮去重关键词',s.keyword_count.toLocaleString()),panel('全站规划页面',data.plans.length),
      panel('现有页面优化',existing.length),panel('商业候选',commercial.length),panel('内容计划',content.length+newContent.length));
    view.append(metrics,el('p','先审核页面，再安排执行。已有 URL 与历史价值可在保护表核对。'));
    const steps=el('div',undefined,'actions');
    for(const k of ['planning','effective','existing'])steps.append(link(names[k],'#'+k,'primary'));view.append(steps);
    view.append(el('p',s.status==='complete'?'分析已核对':'阶段性草案 · '+data.research.length+' 组仍待专项证据','notice'));
  }
  if(key==='scope'){
    view.append(el('p',data.scope.keyword_records.toLocaleString()+' 条行业词记录 · '+data.scope.distinct_keywords.toLocaleString()+
      ' 个去重词 · '+data.scope.evidence_records.toLocaleString()+' 条辅助记录'));
    if(data.scope.delta){view.append(el('p','与 '+data.scope.delta.previous_revision+' 对比，新增 '+data.scope.delta.added_queries+
      ' 个词，减少 '+data.scope.delta.removed_queries+' 个词。','notice'));}
    view.append(...searchable(data.scope.sources,rs=>table(rs,[['id','来源'],['file','实际文件'],['role','用途'],
      ['records','总行'],['keyword_records','行业词记录'],['new_queries','首次计入词']])));
    view.append(downloads([['范围锁及来源差异','scope-lock.json'],['来源登记','source-register.json'],['原始观察','raw-observations.jsonl']]));
  }
  if(key==='planning')pagesOverview();
  if(key==='existing')view.append(...searchable(existing,rs=>list(rs,pageCard),existingOptions));
  if(key==='commercial')view.append(...searchable(commercial,rs=>list(rs,candidateCard),candidateOptions));
  if(key==='content'){
    view.append(el('h3','更新已有文章'),...searchable(content,rs=>list(rs,pageCard),existingOptions));
    view.append(el('h3','新增内容候选'),list(newContent,candidateCard));
  }
  if(key==='inventory'){
    const search=el('input');search.type='search';search.setAttribute('aria-label','搜索架构树');search.placeholder='搜索架构树';
    const area=el('div',undefined,'panel');view.append(search,area);
    const show=()=>area.replaceChildren(tree(data.plans.filter(p=>p.plan_kind==='existing'&&JSON.stringify(p).toLowerCase().includes(search.value.toLowerCase()))));
    search.oninput=show;show();
  }
  if(key==='effective')organizedLibrary();
  if(key==='groups')view.append(...searchable(data.groups,rs=>list(rs,g=>{
    const card=el('article',undefined,'row'), info=el('div');
    card.append(el('strong',g.title),el('p',g.english_topic+' · '+g.keyword_count+' 词 · '+text(g.action),'subtle'),
      el('p','搜索意图 · '+text(g.intent)+' · 现页覆盖 · '+(g.coverage==='partial'?'部分覆盖':text(g.coverage))),
      el('p','买家需求 · '+g.buyer_need),el('p','代表词 · '+[g.primary_keyword,...g.secondary_keywords.slice(0,3)].filter(Boolean).join('、')));
    if(g.page_url)card.append(link(g.page_name||g.page_url,g.page_url));
    if(g.candidate_url)card.append(el('p','建议路径 · '+g.candidate_url));
    info.append(el('p','需求组号 · '+g.id),el('p',g.remaining_need||'未记录额外覆盖缺口。'));card.append(detail('展开依据',info));
    return card;
  })),downloads([['需求组 CSV','opportunities.csv']]));
  if(key==='gaps')view.append(...searchable(data.gaps,rs=>table(rs,[['group_id','组号'],['url','竞品页面'],['page_review','实页判断'],['rank_rows','同词排名'],['top_rows','整页指标']])),
    downloads([['竞品差距 CSV','competitor-gaps.csv']]));
  if(key==='questions'){
    view.append(list(data.questions,q=>{
      const area=el('article',undefined,'row');area.append(el('h3',q.id+' · '+q.question),el('p',q.evidence),
        el('p',q.keyword_count+' 个相关词 · '+q.examples.join('、'),'subtle'),editor(q.id,businessOptions,false,true));return area;
    }),downloads([['下载企业答复给 Codex','/api/business']]));
  }
  if(key==='history')view.append(el('p','计划原址优化和审核新 URL 时会对照该表。'),
    ...searchable(data.history,rs=>table(rs,[['original_url','原网址'],['final_url','目标网址'],['protection_status','保护状态'],['protection_reason','保护依据']])),
    downloads([['完整历史 URL 表','history-protection.csv']]));
  if(key==='research')view.append(el('p','同一缺失证据按组处理。排除、储备和待补分析记录可下载。'),
    ...searchable(data.research,rs=>table(rs,[['title','需求组'],['keyword_count','词数'],['missing_evidence','缺什么'],['method','如何补']])),
    downloads([['专项研究','intent-research.csv'],['归档词','archive.csv'],['全量逐词','keyword-analysis.csv'],['验收状态','validation.json']]));
  if(key==='schedule'||key==='handoff'){
    const area=el('div');view.append(area);
    fetch('/api/tasks').then(r=>r.json()).then(result=>{
      area.append(table(result.tasks,[['date','排期'],['title','页面'],['decision','处理方式'],['url','目标网址']]));
    });
    view.append(el('p','在页面视图选好处理方式并填写日期，任务会出现在此处。'));
    if(key==='handoff')view.append(link('下载 SEO 任务交给 Codex','/api/tasks','primary'));
  }
}
async function start(){
  try{
    const endpoints=await Promise.all([fetch('workbench-data.json'),fetch('/api/state')]);
    [data,state]=await Promise.all(endpoints.map(r=>r.json()));
    document.querySelector('#project').textContent=data.project;
    document.querySelector('#revision').textContent=data.market+' / '+data.language+' · '+data.revision;
    status.textContent=Object.keys(state.choices).length?'已保存 '+Object.keys(state.choices).length+' 项':'暂无已保存选择';
    for(const [label,items] of Object.entries(navGroups)){
      nav.append(el('h2',label));for(const [id,title] of Object.entries(items))nav.append(link(title,'#'+id));
    }
    window.addEventListener('hashchange',draw);draw();
  }catch(error){
    view.replaceChildren(el('h2','请启动本机工作台'),el('p','在 Codex 中说“打开这版 SEO 增长工作台”。本机入口支持保存并重新打开审核及排期。'));
  }
}
start();
