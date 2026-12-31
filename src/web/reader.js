// Embedded in the same lexical scope as the safely serialized snapshot.
function createReader(data){
let online;
const $=id=>document.getElementById(id);
// Header wrapping changes the initial space above the sticky sidebar.
const header=document.querySelector('header'),sidebar=$('list').parentElement;
new ResizeObserver(()=>sidebar.style.setProperty('--header-height',header.offsetHeight+'px')).observe(header);
new IntersectionObserver(([entry])=>sidebar.classList.toggle('stuck',!entry.isIntersecting)).observe(header);
const names={E:'实验',A:'资产'};
const esc=s=>s.replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;');
const ids=/@([EAK]\d+(?:\/R\d+)?)(?![\w/])/g;
const labels={input:'登记的输入',origin:'运行产物',mention:'文档提及',report:'相关材料'};
const richLabels=new Set(['目的','交接','用途','做法','结果','使用','适用']);
let mode,rows,tab,selected,byId,links;
let projectFilter=null;
let trash=false, timeline=false;
const deleted=key=>data.deleted_ids.includes(key)||data.deleted_ids.includes(key.split('/')[0]);
const dateLabel=r=>(r.start?.label||'时间未知')+(r.date_inferred?' · 据运行推算':'');
function chronological(items,reverse=false){
  const direction=reverse?-1:1;
  const number=row=>Number((row.key||row.id).match(/[0-9]+$/)[0]);
  return [...items].sort((a,b)=>{
    const x=a.start,y=b.start;
    if(Boolean(x)!==Boolean(y))return x?-1:1;
    if(x&&y){
      if(x.day!==y.day)return direction*(x.day<y.day?-1:1);
      if(Boolean(x.instant)!==Boolean(y.instant))return x.instant?-1:1;
      if(x.instant!==y.instant)return direction*(x.instant<y.instant?-1:1);
    }
    return number(a)-number(b);
  });
}
let assetKind='';
const workspaceProjects=()=>data.starter?
  [...new Set(data.records.map(r=>r.project).filter(Boolean))]:data.projects;
function url(key,{from,guide,report,body}={}){
  const query=new URLSearchParams();
  if(deleted(key))query.set('trash','1');
  if(data.starter)query.set('sample','1');
  else if(projectFilter!==null)query.set('project',projectFilter);
  if(from)query.set('from',from);
  if(body)query.set("body","1");
  if(report)query.set('report',report);
  return '#'+mode+'/'+key+(guide?'/guide/'+guide:'')+(query.size?'?'+query:'');
}
const field=(r,key)=>r.sections[0].body.split('\n').find(l=>l.startsWith('- '+key+'：'))?.split('：').slice(1).join('：')||'';
const assetType=r=>field(r,'类型')||'其他';
function ref(key, options){
  key=data.moved?.[key]||key;
  if(!links[key])return esc(key);
  const kind=key.includes('/')?'来源运行':key.startsWith('A')?'资产':'来源实验';
  const mark=deleted(key)?' · '+kind+'已移入回收站':'';
  if(mark&&!data.web)return esc(key+mark);
  return '<a class="ref" href="'+esc(url(key,options))+'">'+esc(key+mark)+'</a>';
}
function locationText(text){
  const marker=/^@(A\d+)(?=\s|$)/.exec(text);
  if(marker&&deleted(marker[1]))return ref(marker[1])+esc(text.slice(marker[0].length));
  if(!marker||!byId[marker[1]])return esc(text);
  return '<a class="ref" data-compact-preview aria-haspopup="dialog" href="'+esc(url(marker[1]))+'">'+
    marker[0]+'</a>'+esc(text.slice(marker[0].length));
}
// Marked only tokenizes. All elements and attributes below are chosen by the reader.
function sound(title,file,url,path){
  const key=path?' data-path="'+esc(path)+'"':'';
  return '<span class="sound"'+key+' data-title="'+esc(title)+'" data-mime="'+esc(file.mime)+'">'+
    '<span>'+esc(title)+'</span><button type="button" aria-label="播放 '+esc(title)+'">播放</button>'+
    '<a download href="'+url+'">下载原件</a><small role="status"></small></span>';
}
function illustration(token,doc){
  let path=token.href;
  try{path=decodeURIComponent(path)}catch{}
  const file=doc?.files?.find(f=>f.path===path);
  if(file?.type==='audio'){
    const title=token.text||file.alt||path;
    if(!data.web || !file.available)
      return '<span class="muted">'+esc(title)+' · '+(!data.web?'请回工作台试听':'已存音频缺失或损坏')+'</span>';
    const params=new URLSearchParams({id:doc.id,rev:doc.rev,file:path});
    if(doc.item)params.set('item',doc.item);
    return sound(title,file,esc('/api/file?'+params),path);
  }
  const name = file?.plugin || /\.([A-Za-z][A-Za-z0-9_-]*)\.json$/.exec(path)?.[1];
  if(name && !doc?.images?.some(img=>img.path===path)){
    const title = esc(token.text||file?.alt||path);
    const missing = file?.supported===false || (data.web && !Object.hasOwn(data.plugins,name));
    const note = missing ? '缺少可视化插件 '+esc(file?.missing?.join('、')||name) : !file ? '未保存 '+esc(name)+' 数据' :
      !file.available ? '已存图表数据缺失' : !data.web ? '请在本机工作台查看图表' : '';
    const fallback = '<span class="muted">'+title+' · '+note+'</span>';
    if(!data.web || !file?.available) return fallback;
    const params=new URLSearchParams({id:doc.id,rev:doc.rev,file:path});
    if(doc.item)params.set('item',doc.item);
    if(missing) return fallback+' <a download href="'+esc('/api/file?'+params)+'">'+(name==='html'?'下载源码':'下载原始数据')+'</a>';
    return '<span class="chart" data-anchor-kind="'+esc(data.plugins[name])+'" data-plugin="'+esc(name)+'" data-title="'+title+'" data-path="'+esc(path)+'" data-src="'+
      esc('/api/file?'+params)+'">'+title+' · 读取图表…</span>';
  }
  const image=doc?.images?.find(i=>i.path===path);
  const alt=esc(token.text||image?.alt||path);
  if(!data.web||!image?.available){
    const note=!image?'这张图未保存':!data.web?'请在本机工作台查看原图':'已存图片缺失';
    return '<span class="muted">'+alt+' · '+note+'</span>';
  }
  const params=new URLSearchParams({id:doc.id,rev:doc.rev,image:path});
  if(doc.item)params.set('item',doc.item);
  const src=esc('/api/image?'+params);
  return '<span class="illustration" data-path="'+esc(path)+'"><button type="button" aria-label="放大图片"><img loading="lazy" src="'+src+
    '" alt="'+alt+'"></button>'+alt+'<a download="'+esc(path.split('/').pop())+'" href="'+src+'">下载原图</a></span>';
}
document.addEventListener('error',e=>{
  if(e.target.matches?.('.illustration img'))e.target.closest('.illustration').textContent=e.target.alt+' · 已存图片缺失';
},true);
document.addEventListener('click',e=>{
  const img=e.target.closest('.illustration button')?.querySelector('img');
  if(!img)return;
  const viewer=document.createElement('dialog');
  viewer.className='image-view';
  viewer.innerHTML='<div class="dialog-head"><strong></strong><button type="button" aria-label="关闭">×</button></div>'+
    '<div class="zoom-area"></div>';
  viewer.querySelector('strong').textContent=img.alt;
  const large=img.cloneNode();
  large.loading='eager';
  large.onclick=()=>large.classList.toggle('full');
  viewer.querySelector('.zoom-area').append(large);
  viewer.querySelector('button').onclick=()=>viewer.close();
  viewer.onclick=event=>{if(event.target===viewer)viewer.close()};
  viewer.onclose=()=>viewer.remove();
  document.body.append(viewer);
  viewer.showModal();
});
/*MARKDOWN*/
function rich(text, from){
  let fenced=false;
  return text.split('\n').map(line=>{
    if(/^\s*(?:```|~~~)/.test(line)){fenced=!fenced;return esc(line)}
    if(fenced)return esc(line);
    return line.split(/(`[^`]*`)/g).map((part,i)=>i%2?esc(part):
      esc(part).replace(ids,(whole,key)=>links[key]?ref(key,{from}):whole)).join('');
  }).join('\n');
}
const sectionField=(s,name)=>field({sections:[s]},name);
function summary(r,s=r.sections[0]){
  const body=s.markdown||'';
  const first=body.split('\n').find(line=>line.trim()&&!/^#{1,6}\s/.test(line));
  if(!first)return '';
  const heading=first.trimStart().toLowerCase().startsWith('<details')
    ?disclosureHead.exec(body.slice(body.indexOf(first)))?.[2]:null;
  const text=(heading||first).trim();
  return text?'摘录 · '+text.slice(0,115)+(text.length>115?'…':''):'';
}
function* visibleFields(r,s,includeArchived=false){
  const run=s.key.includes('/');
  yield [s.key];
  for(const move of s.moves||[])yield [move.previous_id];
  yield [run?s.label.slice(s.label.indexOf(' ')+1):r.title];
  if(!run)yield [r.project];
  if(r.id.includes('/'))yield [r.title];
  const labels=run?['状态','做法','结果','经手']:r.id.startsWith('A')?['类型','用途','版本']:['目的','交接'];
  for(const name of labels)yield [sectionField(s,name)];
  for(const text of [s.origin,s.source,s.occurred_at])yield [text];
  yield [s.markdown,{body:true}];
  if(!s.inputs)yield [sectionField(s,'使用')];
  for(const i of s.inputs||[])for(const text of [i.role,i.ref,i.detail])yield [text];
  for(const item of s.locations||[])for(const text of [item.location,item.name,item.description])yield [text];
  if(!s.locations)for(const line of s.body.split('\n'))if(line.startsWith('- 位置：'))yield [line.slice(5)];
  for(const g of s.guides||[])if(g.rev===s.guide_rev&&!g.withdrawn){
    for(const text of [g.applies,g.verify,g.text,g.source])yield [text,{guide:g.rev}];
  }
  for(const c of s.corrections||[])for(const text of [c.statement,c.basis])yield [text];
  const materials=(s.attachments||[]).filter(a=>includeArchived||!a.archived);
  for(const a of materials)if(a.markdown)yield [a.markdown,{report:a.item,archived:a.archived}];
  for(const a of materials){
    const target={report:a.item,archived:a.archived};
    for(const text of [a.name,a.description,a.location,a.path])yield [text,target];
  }
}
function searchDirectory(q,scope=projectRows()){
  const hits=[];
  const includeArchived=$('include-archived')?.checked===true;
  for(const r of scope){
    if(!names[r.id[0]]||(trash&&tab!==r.id[0]))continue;
    for(const s of r.sections){
      for(const [text,options] of visibleFields(r,s,includeArchived)){
        if(!text)continue;
        const pos=text.toLowerCase().indexOf(q);
        if(pos===-1)continue;
        const start=Math.max(0,pos-30), end=start+115;
        const snippet=(start?'…':'')+text.slice(start,end)+(end<text.length?'…':'');
        hits.push({r,s,options,snippet,exact:s.key.toLowerCase()===q});
        break;
      }
    }
  }
  hits.sort((a,b)=>b.exact-a.exact||(b.s.key.includes('/')?b.s:b.r).updated_at?.localeCompare(
    (a.s.key.includes('/')?a.s:a.r).updated_at||'')||a.s.key.localeCompare(b.s.key));
  return hits.map(({r,s,options,snippet})=>{
    const run=s.key.includes('/');
    const archived=options?.archived===true;
    return '<a class="hit" '+(online?.reading.dot(r)||'')+(archived?' data-archived="true"':'')+' data-record="'+s.key+'"'+(options?.report?' data-item="'+options.report+'"':'')+' href="'+esc(url(s.key,options))+'"><small>'+s.key+
      (run?' · '+esc(r.title):'')+(archived?' <em class="archive-badge">已归档</em>':'')+'</small><strong>'+esc(run?s.label.split(' ').slice(1).join(' '):r.title)+
      '</strong><span>摘录 · '+esc(snippet)+'</span></a>';
  }).join('');
}
function projectRows(){
  return rows.filter(r=>names[r.id[0]]&&r.project===projectFilter);
}
function columnHeaders(labels){
  return '<thead><tr>'+labels.map(label=>'<th scope="col">'+esc(label)+'</th>').join('')+'</tr></thead>';
}
function assetDirectory(assets){
  const kinds=[...new Set(assets.map(assetType))].sort((a,b)=>a.localeCompare(b,'zh-CN'));
  const groups=kinds.map(kind=>({kind, records:assets.filter(r=>assetType(r)===kind)})).filter(g=>g.records.length);
  if(assetKind&&!groups.some(g=>g.kind===assetKind))assetKind='';
  const typeButtons=[{kind:'', name:'全部', count:assets.length},
    ...groups.map(g=>({kind:g.kind,name:g.kind,count:g.records.length}))];
  $('asset-types').hidden=groups.length<2;
  $('asset-types').innerHTML=typeButtons.map(g=>'<button type="button" data-kind="'+esc(g.kind)+
    '" aria-pressed="'+(assetKind===g.kind)+'">'+esc(g.name)+' '+g.count+'</button>').join('');
  if(!assets.length)return '';
  return '<table class="compact" aria-label="资产目录"><thead><tr><th scope="col">编号</th><th scope="col">资产</th>'+
    '<th scope="col" class="version-col">版本</th></tr></thead>'+
    groups.filter(g=>!assetKind||g.kind===assetKind).map(group=>'<tbody><tr><th scope="rowgroup" colspan="3">'+
      esc(group.kind)+' · '+group.records.length+'</th></tr>'+
      group.records.map(r=>{
        const version=field(r,'版本');
        return  '<tr data-record="'+r.id+'"><td class="mono">'+r.id+'</td><td><a href="'+esc(url(r.id))+'" aria-current="'+
          (selected===r.id)+'">'+esc(r.title)+'</a></td><td class="version" title="'+esc(version)+'">'+
          esc(version||'—')+'</td></tr>';
      }).join('')+'</tbody>').join('')+'</table>';
}
function orderedExperiments(experiments){
  const order=$('order').value;
  const rows=order==='date'?chronological(experiments,true):[...experiments];
  const direction=order==='id-asc'?1:order==='id-desc'?-1:0;
  return rows.sort((a,b)=>{
    const pinned=Number(!!b.pinned)-Number(!!a.pinned);
    if(pinned || !direction || a.id.includes('/') || b.id.includes('/'))return pinned;
    return direction*(Number(a.id.slice(1))-Number(b.id.slice(1)));
  });
}
let lastDirectory;
function experimentDirectory(experiments){
  if(!experiments.length)return '';
  return '<table class="compact" aria-label="实验目录">'+columnHeaders(['编号','实验'])+'<tbody>'+
    orderedExperiments(experiments).map(r=> '<tr '+(online?.reading.dot(r)||'')+' data-record="'+r.id+'"><td class="mono">'+r.id+'</td><td><a href="'+esc(url(r.id))+'" aria-current="false">'+esc(r.title)+'</a>'+
      (online?.pinButton(r)||'')+
      ($('order').value==='date'?'<small class="summary" title="'+esc(r.display_date||'')+'">'+esc(dateLabel(r))+'</small>':'')+
      (summary(r)?'<small class="summary">'+esc(summary(r))+'</small>':'')+'</td></tr>').join('')+'</tbody></table>';
}
function showList(){
  const q=$('query').value.trim().toLowerCase().replace(/^@/,'');
  const matches=projectRows();
  const experiments=matches.filter(r=>r.id.startsWith('E'));
  const assets=matches.filter(r=>r.id.startsWith('A'));
  $('tabs').innerHTML=Object.keys(names).map(k=>'<button data-tab="'+k+'" aria-pressed="'+(k===tab)+'">'+
    names[k]+'<small>'+data.records.filter(r=>r.id.startsWith(k)&&r.project===projectFilter).length+
    '</small></button>').join('');
  $('tabs').hidden=!projectFilter&&tab==='A';
  $('ordering').hidden=tab==='A'&&(!data.web||data.starter);
  $('order').hidden=$('order').labels[0].hidden=tab==='A';
  $('trash-link').hidden=!data.web||data.starter||!projectFilter;
  $('trash-link').textContent=trash?'返回'+names[tab]:'回收站';
  $('trash-link').href=directoryUrl(projectFilter,tab,!trash);
  $('order').labels[0].textContent=trash?'回收站排序':'实验排序';
  $('asset-types').hidden=true;
  const only=online?.reading.directory(experiments,$('query').value.trim(),tab==='E'&&!trash&&!data.starter&&!!projectFilter);
  const visible=only?experiments.filter(online.reading.unread):experiments;
  let directory;
  if(trash&&tab==='E'){
    const parents=experiments.filter(r=>!r.id.includes('/'));
    const runs=experiments.filter(r=>r.id.includes('/'));
    const group=(name,content)=>content?'<h3>'+name+'</h3>'+content:'';
    directory=group('已删除的实验',q?searchDirectory(q,parents):experimentDirectory(parents))+
      group('单独删除的运行',searchDirectory(q,orderedExperiments(runs)));
  }else directory=q?searchDirectory(q,only?visible:matches):tab==='A'?assetDirectory(assets):experimentDirectory(visible);
  // Keep the directory DOM when navigating between otherwise identical rows.
  const list=$('list');
  if(!directory||directory!==lastDirectory)list.innerHTML=directory||'<p class="muted empty">'+(only?(q?'没有匹配的未阅实验':'当前项目没有未阅实验'):q?'当前类别没有匹配记录':'当前类别暂无记录')+'</p>';
  lastDirectory=directory;
  if(tab==='E'&&!q&&directory){
    list.querySelector('a[aria-current="true"]')?.setAttribute('aria-current','false');
    if(selected)list.querySelector('[data-record="'+CSS.escape(selected)+'"] a[aria-current]')?.setAttribute('aria-current','true');
  }
}
function facts(entries){
  return entries.length?'<div class="detail-data"><table class="compact kv"><tbody>'+
    entries.map(([name,html])=>'<tr'+(name==='交接'?' class="strong-row"':'')+'><th scope="row">'+
      esc(name)+'</th><td>'+html+'</td></tr>').join('')+'</tbody></table></div>':'';
}
function blockTable(title,headers,body){
  return '<section class="table-block"><h2>'+esc(title)+'</h2><div class="detail-data table-scroll"><table class="compact">'+
    columnHeaders(headers)+'<tbody>'+body+'</tbody></table></div></section>';
}
function renderInputs(s){
  if(!s.inputs.length)return '无';
  return s.inputs.map(i=>{
    const guide=i.guide_rev && byId[i.ref]?.sections[0];
    const published=guide?.guides?.find(g=>g.rev===i.guide_rev);
    const status=published?.withdrawn?' · 已撤下':guide&&guide.guide_rev!==i.guide_rev?' · 历史版本':'';
    const version=guide?' <a href="'+url(i.ref,{from:s.key,guide:i.guide_rev})+'">说明 rev '+i.guide_rev+status+'</a>':'';
    const title=esc(i.role)+(i.ref?' '+ref(i.ref,{from:s.key})+' '+esc(byId[i.ref]?.title||'') :'');
    const label='登记时的资产 · rev '+i.ref_rev;
    const history=!i.ref_rev?'':online&&!data.starter?
      '<button type="button" class="input-asset" data-asset="'+esc(i.ref)+'" data-rev="'+i.ref_rev+'">'+label+
      '</button> · <a href="'+url(i.ref,{from:s.key})+'">当前资产</a>':esc(i.ref)+' · '+label;
    const detail=[esc(i.detail||''),history,version].filter(Boolean).join(' · ');
    return detail?'<details><summary>'+title+'</summary>'+detail+'</details>':'<div>'+title+'</div>';
  }).join('');
}
function renderGuides(s,guideRev,from){
  if(!s.guides?.length)return '';
  return [...s.guides].reverse().map(g=>{
    const status=g.withdrawn?'已撤下':g.rev===s.guide_rev?'当前版本':'历史版本';
    const label=(g.rev===s.guide_rev?'操作说明':'原操作说明')+' · rev '+g.rev+' · '+status;
    const entries=[['适用',renderMarkdown(g.applies,from)],['验收',renderMarkdown(g.verify,from)]];
    if(g.source)entries.push(['来源',/^@A\d+$/.test(g.source)?rich(g.source,from):esc(g.source)]);
    if(g.withdrawn)entries.push(['撤下依据',esc(g.withdrawn.reason)]);
    const content=facts(entries)+
      (g.text?'<div class="md">'+renderMarkdown(g.text,from)+'</div>':'')+
      (!g.text?'<p>复查旧步骤时请核对来源版本。浮动来源无法还原旧正文。</p>':'');
    return '<details id="guide-'+g.rev+'"'+(guideRev===g.rev?' open':'')+
      '><summary>'+label+'</summary>'+content+'</details>';
  }).join('');
}
function renderLocations(s,plain){
  const locations=[...(s.locations||[]),...plain.map(location=>({location}))];
  if(!locations.length)return '';
  const environment=sectionField(s,'类型')==='环境';
  const named=locations.some(item=>item.name), described=locations.some(item=>item.description);
  const headers=[!environment&&'角色',named&&'简称',environment?'入口':'具体位置',described&&'说明'].filter(Boolean);
  return blockTable(environment?'访问入口':'存放位置',headers,locations.map((item,i)=>{
    return '<tr class="place">'+
      (environment?'':'<td class="place-role'+(i?'':' primary')+'">'+(i?'副本':'主位置')+'</td>')+
      (named?'<td>'+esc(item.name||'')+'</td>':'')+
      '<td><span class="place-address">'+locationText(item.location)+'</span>'+
      '<button type="button" class="copy-place" aria-label="复制地址">复制</button>'+
      '</td>'+
      (described?'<td class="place-description">'+esc(item.description||'')+'</td>':'')+'</tr>';
  }).join(''));
}
document.addEventListener('click',async event=>{
  const copy=event.target.closest('.copy-place');
  if(!copy)return;
  const address=copy.previousElementSibling;
  try{
    await navigator.clipboard.writeText(address.textContent);
    copy.textContent='已复制';
  }catch{
    window.getSelection().selectAllChildren(address);
    copy.textContent='已选中，请手动复制';
  }
  setTimeout(()=>copy.textContent='复制',2000);
});
function renderRelations(s){
  const incoming=links[s.key].incoming.filter(edge=>edge.kind!=='origin'&&!edge.deleted);
  if(!incoming.length)return '';
  const count=new Set(incoming.map(edge=>edge.ref)).size;
  return '<details class="references"><summary>引用记录 · '+count+'</summary>'+
    '<div class="table-scroll"><table class="compact">'+columnHeaders(['编号','记录或材料','用途'])+
    '<tbody>'+incoming.map(edge=>{
    const other=byId[edge.ref.split('/')[0]];
    const section=other.sections.find(item=>item.key===edge.ref);
    const name=edge.title||section?.label||other.title;
    const state=edge.kind==='input'&&sectionField(s,'类型')==='环境'&&section&&sectionField(section,'状态');
    return '<tr><td class="mono">'+edge.ref+'</td><td><a href="'+esc(url(edge.ref,{report:edge.item}))+
      '">'+esc(name)+'</a>'+(state?'<small class="summary">上次登记为'+esc(state)+'</small>':'')+'</td><td>'+esc(labels[edge.kind]+(edge.role?' · '+edge.role:''))+'</td></tr>';
  }).join('')+'</tbody></table></div></details>';
}
function attachmentView(entry,id,rev){
  const file=entry.file;
  if(!file)return [entry.saved?'已存报告':entry.type==='skill'?'skill':entry.type+' · 仅位置',''];
  if(!file.available)return ['已存文件缺失或损坏',''];
  if(!data.web)return [file.mime.startsWith('audio/')?'已保存原件，请回工作台试听':'已保存原件，请回工作台查看或下载',''];
  const url=esc('/api/attachment?'+new URLSearchParams({id,rev,item:entry.item}));
  if(file.mime.startsWith('audio/'))return ['已保存',sound(entry.name,file,url)];
  const image=file.mime.startsWith('image/');
  const preview=image?'<button type="button" aria-label="放大图片"><img loading="lazy" src="'+url+
    '&amp;preview=1" alt="'+esc(entry.name)+'"></button>':'';
  const link='<a href="'+url+'" download="'+esc(file.name)+'">下载原件</a>';
  const status=(entry.type==='audio'||(entry.type==='image'&&!image))?'已保存，仅可下载':'已保存';
  return [status,'<div class="attachment-file illustration">'+preview+link+'</div>'];
}
// Keep source text searchable, but parse folded documents only when needed.
function hydrate(doc){
  if(!doc?.hasAttribute('data-pending'))return;
  const key=doc.dataset.pending;
  const record=byId[key.split('/')[0]];
  const section=record.sections.find(s=>s.key===key);
  const item=Number(doc.closest('[data-item]')?.dataset.item);
  const source=item?section.attachments.find(a=>a.item===item):section;
  if(!source)return;
  doc.innerHTML=renderMarkdown(source.markdown,key,!item,
    {id:key,rev:record.rev,item:item||undefined,images:source.images,files:source.files});
  delete doc.dataset.pending;
}
document.addEventListener('toggle',event=>{
  const el=event.target;
  if(el.isConnected&&el.open&&el.matches('details.run,details[data-item]')){
    hydrate(el.querySelector(':scope > article[data-pending]'));
    online?.questions?.schedule();
  }
},true);
function renderSection(s,focus,guideRev,from,historical){
  const run=s.key.includes('/');
  const sections=[], entries=[], locations=[], meta=[];
  const record=historical||byId[s.key.split('/')[0]];
  const defer=online&&!historical&&!record.deleted;
  let state='',who='';
  for(const line of s.body.split('\n')){
    if(!line.trim()) continue;
    const m=line.match(/^- ([^：]{1,12})：(.*)$/);
    if(!m){sections.push('<p class="note">'+rich(line,run?s.key:from)+'</p>');continue}
    const [,name,val]=m;
    if(!val.trim()||(name==='使用'&&s.inputs?.length===0))continue;
    if(s.markdown&&['目的','交接','做法','结果','用途'].includes(name))continue;
    if(run&&name==='状态'){state=val.trim();continue}
    if(run&&name==='经手'){who=val;continue}
    if(name==='位置'&&s.key.startsWith('A')){locations.push(val);continue}
    const content=name==='使用'&&s.inputs?renderInputs(s):richLabels.has(name)?rich(val,run?s.key:from):esc(val);
    entries.push([name==='使用'?(state==='待执行'?'计划输入':'登记的输入'):name,content]);
  }
  if(who)meta.push(['经手',esc(who)]);
  for(const [name,val] of [['开始时间',s.occurred_at],['首次入账',s.created_at||(!run&&record.created_at)],['更新时间',s.updated_at||record.updated_at],['修订号',record.rev]]){
    if(val)meta.push([name,esc(String(val))]);
  }
  if(s.markdown){
    if(defer&&run&&focus!==s.key){
      sections.push('<article class="md" id="'+s.key+'-body" tabindex="-1" data-pending="'+s.key+'"></article>');
    }else sections.push('<article class="md" id="'+s.key+'-body" tabindex="-1">'+
      renderMarkdown(s.markdown,s.key,run,{id:s.key,rev:record.rev,images:s.images,files:s.files})+'</article>');
  }
  if(s.origin)entries.push(['产自',ref(s.origin)]);
  if(s.source)entries.push(['来源',esc(s.source)]);
  const outputs=historical?[]:links[s.key].incoming.filter(edge=>edge.kind==='origin');
  if(outputs.length)entries.push(['产物',outputs.map(edge=>ref(edge.ref,{from:s.key})).join(' ')]);
  let text=sections.join('')+facts(entries)+renderLocations(s,locations)+renderGuides(s,guideRev,from);
  for(const correction of s.corrections||[]){
    text+='<div class="handoff"><strong>更正 · '+esc(correction.at)+'</strong>'+
      facts([['事实',renderMarkdown(correction.statement,run?s.key:from)],['依据',esc(correction.basis)]])+'</div>';
  }
  if(s.attachments?.length){
    text+='<h3>附件 · '+s.attachments.length+' 份</h3>';
    const material=a=>{
      const fields=[];
      const [status,controls]=attachmentView(a,s.key,record.rev);
      if(a.description)fields.push(['说明',renderMarkdown(a.description,run?s.key:from)]);
      if(a.location)fields.push([a.type==='skill'?'Git 仓库':'位置',locationText(a.location)]);
      if(a.path||a.type==='skill')fields.push(['子目录',esc(a.path||'仓库根目录')]);
      let article='';
      if(a.saved&&!a.file){
        article=defer?'<article class="md" data-pending="'+s.key+'"></article>':
          '<article class="md">'+renderMarkdown(a.markdown,s.key,false,
            {id:s.key,rev:record.rev,item:a.item,images:a.images,files:a.files})+'</article>';
      }
      return '<details data-item="'+a.item+'" id="'+s.key+'-report-'+a.item+'" tabindex="-1"><summary>'+
        esc(a.name)+' · '+esc(status)+'</summary>'+facts(fields)+
        article+'</details>'+controls;
    };
    const active=s.attachments.filter(a=>a.archived!==true);
    const archived=s.attachments.filter(a=>a.archived===true);
    text+=active.map(material).join('');
    if(archived.length){
      text+='<details class="archive-group" data-archive-group="'+esc(s.key)+'" id="'+esc(s.key)+'-archive" tabindex="-1"><summary>已归档（'+
        archived.length+'）</summary>'+archived.map(material).join('')+'</details>';
    }
  }
  if(meta.length)text+='<details><summary>详情</summary>'+facts(meta)+'</details>';
  if(!run)return (s.label?'<h2 class="divider">'+esc(s.label)+'</h2>':'')+text;
  text+=renderRelations(s);
  const color=['失败','中断'].includes(state)?'bad':'';
  const preview=summary(record,s);
  return '<details data-record="'+s.key+'" id="'+s.key+'" tabindex="-1" class="run"'+(focus===s.key?' open':'')+'><summary><strong>'+
    esc(s.label)+'</strong> '+'<span class="state '+color+'">'+esc(state)+'</span>'+(state==='待执行'?' 历史计划，未计入实际使用':'')+
    (s.corrections?.length?' · 有更正':'')+(timeline&&s.start?' · <span title="'+esc(s.occurred_at)+'">'+esc(s.start.label)+'</span>':'')+
    (preview?'<span class="summary preview">'+esc(preview)+'</span>':'')+'</summary>'+
    '<div class="flex"><a href="'+esc(url(s.key))+'">'+s.key+'</a>' +'</div>'+text+'</details>';
}
function detail(r,focus,guideRev,from){
  $('detail').dataset.record=r?.id||'';
  if(!r){
    document.title='Research Box';
    if(focus){
      $('detail').innerHTML='<h2>没有这条记录</h2><p>请从工作台选择记录。</p>';
    }else if(online?.reading.filtered()){
      $('detail').innerHTML='<p>没有匹配的未阅实验，可关闭「仅看未阅」。</p>';
    }else if(trash){
      $('detail').innerHTML='<h2>回收站为空</h2><p>移入回收站的记录可在这里恢复。</p>';
    }else if(online&&!data.starter&&!$('query').value.trim()&&projectFilter&&!Object.keys(byId).length){
      $('detail').innerHTML='<div class="empty"><h1>'+esc(projectFilter)+'</h1><p>把项目名交给 Agent，实际运行后就能登记第一次实验。</p></div>';
      online.startProject('empty');
    }else if(tab==='A'){
      $('detail').innerHTML='<div class="empty"><h1>还没有资产</h1><p>研究 Agent 可以登记数据、代码和模型。资产可在不同项目中复用。</p></div>';
    }else if(workspaceProjects().length){
      const title=projectFilter?'「'+esc(projectFilter)+'」还没有实验':'还没有实验';
      $('detail').innerHTML='<div class="empty"><h1>'+title+'</h1><p>选定项目后，让研究 Agent 通过 MCP 登记第一个实验。</p></div>';
      if(projectFilter)online?.startProject('assets');
    }else{
      $('detail').innerHTML='<div class="empty"><h1>先新建一个项目</h1><p>项目用于归类实验和资产。建好后，把项目名称交给研究 Agent 即可开始登记。</p></div>';
      online?.startProject();
    }
    return;
  }
  const [top,...items]=r.sections;
  const solo=r.id.includes('/');
  const isExp=r.id[0]==='E'&&!solo;
  $('detail').innerHTML=(from?'<a href="'+url(from)+'">← 返回 '+from+'</a>':'')+
    '<div class="line"><b class="id">'+r.id+'</b><span>/</span>'+esc(r.project||field(r,'类型')||'历史操作指南')+'</div><div id="record-title" tabindex="-1">'+(top.markdown?'':'<h1>'+esc(r.title)+'</h1>')+'</div>'+
    (r.deleted?'<p class="handoff">已移入回收站 · '+esc(r.deleted_at)+' · 恢复后可编辑</p>':'')+
    (isExp&&$('order').value==='date'?'<p class="note" title="'+esc(r.display_date||'')+'">开始时间 · '+esc(dateLabel(r))+'</p>':'')+
    (solo?'<p>所属实验 '+ref(r.id.split('/')[0])+' · '+esc(r.title)+'</p>':'')+
    renderSection(top,solo?r.id:focus,guideRev,from)+(isExp&&items.length?'<h2 class="divider">运行记录 <small> &nbsp;'+items.length+' 次</small> '+
      (items.length?'<button class="action-button" id="timeline">'+(timeline?'按登记顺序':'按开始时间')+'</button>':'')+'</h2>':'')+
    (timeline&&isExp?chronological(items):items).map((s,i,all)=>{
      const unknown=item=>!item.start;
      return (timeline&&isExp&&unknown(s)&&(!i||!unknown(all[i-1]))?'<h3>时间未知</h3>':'')+renderSection(s,focus);
    }).join('')+(solo?'':renderRelations(top));
  if($('timeline'))$('timeline').onclick=()=>{timeline=!timeline;detail(r,focus,guideRev,from)};
  document.title=r.id+' · '+r.title+' | Research Box';
  online?.detail(r);
  online?.questions?.schedule();
}
function onBackdrop(el,hide){
  function outside(e){
    const r=el.getBoundingClientRect();
    return e.target===el&&(e.clientX<r.left||e.clientX>r.right||e.clientY<r.top||e.clientY>r.bottom);
  }
  let down=false;
  el.addEventListener('pointerdown',e=>{down=outside(e)});
  el.addEventListener('click',e=>{if(down&&outside(e))hide();down=false});
}
const drawer=$('asset-drawer');
onBackdrop(drawer,()=>drawer.close());
function openAssetDrawer(link,compact=link.hasAttribute('data-compact-preview')){
  const [path,query]=link.hash.split('?');
  const match=path.match(/^#records\/(A\d+)(?:\/guide\/(\d+))?$/);
  const record=match&&byId[match[1]];
  if(!record||record.deleted)return false;
  const guideRev=Number(match[2]);
  const from=new URLSearchParams(query).get('from')||undefined;
  prepareDrawer(record.id,from,guideRev,compact,false);
  displayAsset(record,from,guideRev,false);
  return true;
}
function prepareDrawer(id,from,guideRev,compact,historical){
  drawer.classList.toggle('asset-card',compact);
  drawer.toggleAttribute('data-historical',historical);
  const link=$('drawer-link');
  link.href=url(id,{from,guide:guideRev});
  link.textContent=historical?'打开当前资产页面 ↗':'打开资产页面 ↗';
  const content=$('drawer-content');
  content.replaceChildren();
  content.dataset.record=id;
  if(!drawer.open)drawer.showModal();
  drawer.scrollTop=0;
  online?.questions?.schedule();
  return content;
}
function displayAsset(record,from,guideRev,historical){
  const [top,...more]=record.sections;
  const label=record.id+(historical?' · 登记时 · rev '+record.rev+' · 只读':'');
  $('drawer-content').innerHTML='<div class="line"><b class="id">'+esc(label)+'</b>'+esc(assetType(record))+
    '</div><div id="drawer-title">'+(top.markdown?'':'<h1>'+esc(record.title)+'</h1>')+'</div>'+
    renderSection(top,record.id,guideRev,from,historical&&record)+
    more.map(s=>renderSection(s,record.id,undefined,undefined,historical&&record)).join('')+
    (historical?'':renderRelations(top));
  if(guideRev)$('drawer-content').querySelector('details[open]')?.scrollIntoView({block:'nearest'});
}
async function previewInput(trigger){
  const {asset:id,rev}=trigger.dataset;
  const from=trigger.closest('.run').id;
  const project=byId[from.split('/')[0]].project;
  const content=prepareDrawer(id,from,undefined,false,true);
  // Replacing the loading node invalidates a pending request, even for the same asset.
  const loading=document.createElement('p');
  loading.id='drawer-title';
  loading.textContent='正在读取 '+id+' 的 rev '+rev+'…';
  content.append(loading);
  try{
    const record=await online.assetAt({id,rev,project});
    if(drawer.open&&loading.isConnected)displayAsset(record,from,undefined,true);
  }catch{
    if(!drawer.open||!loading.isConnected)return;
    loading.textContent='无法读取 '+id+' 的 rev '+rev;
    const retry=document.createElement('button');
    retry.textContent='重试';
    retry.className='action-button';
    retry.onclick=()=>previewInput(trigger);
    content.append(retry);
  }
}
drawer.addEventListener('close',()=>{
  if(!drawer.open&&drawer.hasAttribute('data-historical')){
    drawer.removeAttribute('data-historical');
    $('drawer-content').replaceChildren();
  }
});
function plainClick(event){
  return event.button===0&&!event.metaKey&&!event.ctrlKey&&!event.shiftKey&&!event.altKey;
}
function inbox(){
  document.title='工具改进建议 · Research Box';
  const queue=[...data.suggestions].reverse();
  const pending=queue.filter(s=>s.decision==='待审'||s.decision==='暂缓');
  const done=queue.filter(s=>!pending.includes(s));
  const card=s=>'<section class="review" data-suggestion="'+s.id+'"><span>'+s.id+' · '+s.decision+'</span><h2>'+esc(s.problem)+'</h2><small>'+
    (s.source==='mcp.suggest'?'研究 Agent · '+esc(s.actor):esc(s.actor))+
    ' · '+esc(s.at.slice(0,10))+'</small>'+
    (s.rule_id?'<p>规则 '+esc(s.rule_id)+(s.policy_rev?' · 提交时策略 '+s.policy_rev:'')+'</p>':'')+
    '<p>实例　'+esc(s.example)+'</p>'+
    '<p>建议　'+esc(s.proposal)+'</p>'+
    (s.reviewed?'<small>'+esc(s.reviewed.slice(0,10))+' · rev '+s.rev+'</small>':'')+
    (s.reason?'<p>决定依据　'+esc(s.reason)+'</p>':'')+'</section>';
  $('detail').dataset.record='';
  $('detail').innerHTML='<h1>工具改进建议</h1><p class="muted">记录 Research Box 的使用问题和改法。</p>'+
    (pending.length?pending.map(card).join(''):'<p class="divider">暂无待审或暂缓的工具改进建议。</p>')+
    (done.length?'<details><summary>已审查 · '+done.length+' 条</summary>'+done.map(card).join('')+'</details>':'');
  online?.inbox();
}
function directoryUrl(project,kind,deletedOnly=false){
  const query=new URLSearchParams({project});
  if(kind==='A')query.set('kind','A');
  if(deletedOnly)query.set('trash','1');
  return '#records?'+query;
}
function projectMenu(choices){
  const host=$('project-actions');
  host.replaceChildren();
  host.hidden=!choices.length;
  if(host.hidden)return;
  const actions=document.createElement('div');
  actions.className='action-bar';
  const select=document.createElement('select');
  select.className='project-filter';
  select.setAttribute('aria-label','当前项目');
  for(const project of choices)select.add(new Option(project||'待归属资产',project));
  select.value=projectFilter;
  select.onchange=()=>{
    assetKind='';
    const kind=select.value?tab:'A';
    history.pushState(null,'',directoryUrl(select.value,kind,trash&&!!select.value));
    route();
  };
  const label=document.createElement('label');
  label.textContent='项目';
  label.htmlFor=select.id='project-select';
  actions.append(label,select);
  host.append(actions);
  online?.projects(host,actions);
}
function route(){
  if(drawer.open)drawer.close();
  const [path,query]=location.hash.split('?');
  const [,lib,id,revision]=path.match(/^#(records|examples|inbox)(?:\/([EAK]\d+(?:\/R\d+)?)(?:\/guide\/(\d+))?)?$/)||[];
  const params=new URLSearchParams(query);
  const focus=!data.starter&&(lib==='examples'||params.has('sample'))?undefined:(data.moved?.[id]||id);
  mode=lib==='inbox'?'inbox':'records';
  for(const key of ['records','inbox']) $(key).setAttribute('aria-pressed',key===mode);
  document.querySelector('main').classList.toggle('inbox',mode==='inbox');
  if(mode==='inbox'){inbox();online?.questions?.reload();window.scrollTo(0,0);return}
  trash=data.web&&(focus?deleted(focus):params.has('trash'));
  rows=trash?data.trash:data.records;
  const all=[...data.records,...data.trash];
  const choices=[...workspaceProjects()];
  if(all.some(r=>r.id.startsWith('A')&&!r.project))choices.push('');
  const ident=trash&&data.deleted_ids.includes(focus)?focus:focus?.split('/')[0];
  const requested=params.get('project')??all.find(r=>r.id===ident)?.project;
  if(choices.includes(requested))projectFilter=requested;
  if(!choices.includes(projectFilter))projectFilter=choices[0]||'';
  byId=Object.fromEntries(all.filter(r=>r.project===projectFilter).map(r=>[r.id,r]));
  links=Object.fromEntries(Object.entries(data.links).filter(([key])=>byId[key.split('/')[0]]||(!data.web&&deleted(key))));
  for(const [old,current] of Object.entries(data.moved||{}))if(links[current])links[old]=links[current];
  if(ident?.startsWith('A')&&byId[ident]&&assetKind)assetKind=assetType(byId[ident]);
  const fromKey=params.get('from');
  const from=focus&&fromKey?.includes('/')&&links[fromKey]?fromKey:undefined;
  tab=names[ident?.[0]]?ident[0]:params.get('kind')==='A'||(!projectFilter&&choices.includes(''))?'A':'E';
  const candidates=projectRows().filter(r=>r.id[0]===tab);
  selected=ident||(tab==='E'?orderedExperiments(candidates):candidates)[0]?.id;
  projectMenu(choices);
  $('query').value=history.state?.query||'';
  showList();
  if(!ident&&online?.reading.filtered()){
    selected=$('list').querySelector('[data-record]')?.dataset.record.split('/')[0];
    showList();
  }
  detail(byId[selected],focus,Number(revision),from);
  online?.questions?.reload();
  const material=focus&&params.has('report')?$(focus+'-report-'+params.get('report')):null;
  if(material){
    for(let el=material.parentElement?.closest('details');el;el=el.parentElement?.closest('details'))el.open=true;
    hydrate(material.querySelector(':scope > article.md'));
    material.open=true;
    online?.questions?.schedule();
  }
  const prose=focus&&params.has('body')?$(focus+'-body'):null;
  if(prose){
    for(let el=prose.parentElement?.closest('details');el;el=el.parentElement?.closest('details'))el.open=true;
    hydrate(prose);
    if(prose.tagName==='DETAILS')prose.open=true;
    if(prose.matches?.('article.md'))online?.questions?.schedule();
  }
  const destination=material||prose||(revision?$('guide-'+revision)?.querySelector('summary'):focus?.includes('/')?$(focus):null);
  if(destination){destination.scrollIntoView();destination.focus({preventScroll:true})}
  else{
    window.scrollTo(0,0);
    if(focus)$('record-title')?.focus({preventScroll:true});
  }
}
$('stamp').textContent='本地快照';
$('tabs').onclick=e=>{
  const btn=e.target.closest('button');
  if(!btn)return;
  const target=directoryUrl(projectFilter,btn.dataset.tab);
  history.pushState(null,'',target);
  route();
};
$('query').oninput=()=>{
  history.replaceState({query:$('query').value},'',location.href);
  showList();
  if(!selected&&!trash&&$('detail').querySelector('.empty'))detail();
};
$('include-archived').onchange=()=>showList();
$('list').onclick=e=>{
  const hit=e.target.closest('.hit');
  if(!hit||!plainClick(e))return;
  e.preventDefault();
  history.pushState({query:$('query').value},'',hit.hash);
  route();
};
const orderKey='research-box.experiment-order';
const orderSelect=$('order');
try{
  const saved=localStorage.getItem(orderKey);
  if([...orderSelect.options].some(option=>option.value===saved))orderSelect.value=saved;
}catch{} // Offline files and privacy settings may block browser storage.
orderSelect.onchange=()=>{
  try{localStorage.setItem(orderKey,orderSelect.value)}catch{}
  showList();
};
$('asset-types').onclick=e=>{
  const button=e.target.closest('button[data-kind]');
  if(!button)return;
  assetKind=button.dataset.kind;
  showList();
  [...$('asset-types').querySelectorAll('button')].find(b=>b.dataset.kind===assetKind)?.focus();
};
$('detail').addEventListener('click',e=>{
  const input=e.target.closest('.input-asset');
  if(input)return previewInput(input);
  const link=e.target.closest('a[href^="#"]');
  if(!link||!plainClick(e))return;
  if((selected?.startsWith('E')||link.hasAttribute('data-compact-preview'))&&openAssetDrawer(link)){
    e.preventDefault();
    return;
  }
  const run=link?.closest('.run');
  if(!run||!new URLSearchParams(link.hash.split('?')[1]).has('from'))return;
  if(location.hash!==url(run.id))history.replaceState(null,'',url(run.id));
});
$('drawer-close').onclick=()=>drawer.close();
$('drawer-link').onclick=()=>drawer.close();
$('drawer-content').onclick=e=>{
  const link=e.target.closest('a[href^="#"]');
  if(!link||!plainClick(e))return;
  if(openAssetDrawer(link,drawer.classList.contains('asset-card')||link.hasAttribute('data-compact-preview')))e.preventDefault();
  else drawer.close();
};
$('inbox').textContent+=' '+data.suggestions.filter(s=>['待审','暂缓'].includes(s.decision)).length;
for(const key of ['records','inbox']) $(key).onclick=()=>{
  if(location.hash==='#'+key)route();
  else location.hash=key;
};
window.addEventListener('hashchange',route);

function mount(actions){
  if(online)return;
  online=actions;
  route();
}
function refresh(updated){
  Object.assign(data,updated);
  $('stamp').textContent='本机服务';
  $('inbox').textContent='工具改进建议 '+data.suggestions.filter(s=>['待审','暂缓'].includes(s.decision)).length;
  route();
}
if(!data.web)route();
return {
  mount,refresh,route,url,showList,hydrate,
  blocks:(text,run)=>markdownPlan(text,run).blocks,
  setPinned(key,pinned){
    const record=byId[key];
    if(typeof record?.pinned!=="boolean")return;
    record.pinned=pinned;
    return record;
  },
  renderMarkdown,onBackdrop,field,assetType,ids,
  record:key=>byId[key], chooseProject:project=>{projectFilter=project;},
  get page(){return {mode,trash,tab,selected,projectFilter};},
  get starter(){return data.starter;}, get projects(){return data.projects;},
  get enums(){return data.enums;}, get records(){return data.records;},
  get suggestions(){return data.suggestions;}, get plugins(){return data.plugins;}
};
}
