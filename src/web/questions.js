import { $, api, button, bar, dialog, control, choice } from './controls.js';
const { renderMarkdown, url, route } = rbReader;

// The toolbar, overlays and question history are only installed by the live WebUI.
export function installQuestions() {
  const drawer=$('asset-drawer');
  const endpoint = '/api/owner/questions/';
  const post = (action, body) => api(endpoint + action, body);
  function questionButton(handler) {
    const el = button('', handler);
    el.className = 'question-icon';
    el.title = '评论';
    el.setAttribute('aria-label',el.title);
    el.innerHTML = '<svg aria-hidden="true" width="16" height="16" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round">'+
      '<path d="M5 3h10a3 3 0 0 1 3 3v6a3 3 0 0 1-3 3H9l-5 3v-3a3 3 0 0 1-2-3V6a3 3 0 0 1 3-3Z"/><path d="M7 9h6m-3-3v6"/></svg>';
    return el;
  }
  const toolbar = bar();
  toolbar.className = 'question-tools';
  const list = button('评论', () => openList());
  list.className = 'question-list';
  toolbar.append(list);
  $('stamp').before(toolbar);
  const floating = questionButton(() => compose(captured));
  floating.classList.add('question-float');
  floating.title = '评论 (Alt+Q)';
  floating.onpointerdown = e => e.preventDefault();
  floating.hidden = true;
  let captured, pickingNow = false, active = [], serial = 0, frame;
  const markers = [];
  const project = () => rbReader.page.mode === 'inbox' ? '' : rbReader.page.projectFilter || '';
  const scope = () => project() ? {project:project()} : {page_only:true};
  const lookup = key => rbReader.record(key?.split('/')[0]);
  const outside = 'button:not(.read-tag),input,textarea,select,.chart,.sound,.illustration,.question-mark,.question-float,.q-changed';
  const owner = el => el.closest('[data-record]')?.dataset.record;
  const itemOf = el => Number(el.closest('[data-item]')?.dataset.item) || undefined;
  const rootFor = el => el.closest('article.md');
  function address(el) {
    if (drawer.hasAttribute('data-historical')) return;
    const key = owner(el), record = lookup(key);
    const area = drawer.open ? $('drawer-content') : $('detail');
    if (!area.contains(el) || !el.closest('article.md') || !record?.project || record.deleted ||
        rbReader.starter || rbReader.page.trash || rbReader.page.mode !== 'records') return;
    return {target:key,project:record.project,rev:record.rev,item:itemOf(el)};
  }

  // Index rendered text nodes without inserting anything in the user's selection.
  function textMap(root) {
    const nodes = [];
    let text = '';
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
    while (walker.nextNode()) {
      const node = walker.currentNode, el = node.parentElement;
      if (el.closest(outside) || rootFor(el) !== root) continue;
      nodes.push({node,start:text.length});
      text += node.data;
    }
    return {nodes,text};
  }
  function excerpt(range) {
    const start = range.startContainer.nodeType===1 ? range.startContainer : range.startContainer.parentElement;
    const end = range.endContainer.nodeType===1 ? range.endContainer : range.endContainer.parentElement;
    const root = rootFor(start);
    if (!root || root !== rootFor(end) || !address(start) || start.closest(outside) || end.closest(outside) ||
        [...root.querySelectorAll(outside)].some(el=>range.intersectsNode(el))) return;
    const {nodes,text} = textMap(root);
    const segments = nodes.filter(n=>range.intersectsNode(n.node));
    if (!segments.length) return;
    const first = segments[0], last = segments.at(-1);
    const a = first.start+(range.startContainer===first.node ? range.startOffset : 0);
    const b = last.start+(range.endContainer===last.node ? range.endOffset : last.node.length);
    const quote=text.slice(a,b);
    if (!quote.trim()) return;
    const repeated=text.indexOf(quote)!==text.lastIndexOf(quote);
    return {...address(start),anchor:{kind:'text',region:'markdown',quote,repeated,
      prefix:text.slice(Math.max(0,a-32),a),suffix:text.slice(b,b+32)}};
  }
  document.addEventListener('selectionchange',()=>{
    floating.hidden = true;
    const sel = getSelection();
    if (!sel.rangeCount || sel.isCollapsed || pickingNow || rbReader.starter) return;
    const range = sel.getRangeAt(0);
    const el = range.commonAncestorContainer;
    const host = el.nodeType===1 ? el : el.parentElement;
    if (!host.closest('main,#drawer-content') || host.closest('form,dialog:not(.asset-drawer),.chart') ||
        document.querySelector('dialog[open]:not(.asset-drawer)')) return;
    captured = excerpt(range);
    if (!captured) return;
    const rect = range.getBoundingClientRect();
    const parent = drawer.open ? drawer : $('detail');
    const bounds = parent.getBoundingClientRect();
    const top = Math.max(bounds.top, document.querySelector('main').getBoundingClientRect().top);
    const bottom = Math.min(bounds.bottom, innerHeight);
    if (rect.bottom < top || rect.top > bottom) return;
    if (floating.parentNode !== parent) parent.append(floating);
    floating.hidden = false;
    floating.style.left = Math.min(parent.clientWidth-34,Math.max(6,rect.left-bounds.left))+'px';
    const y = rect.top > top+36 ? rect.top-33 : rect.bottom+4;
    floating.style.top = (parent.scrollTop-bounds.top+Math.max(top+4,Math.min(bottom-34,y)))+'px';
  });

  function picking(media) {
    if (pickingNow) {
      pickingNow.classList.remove('picking');
      pickingNow.pick.title='评论';
      pickingNow.pick.setAttribute('aria-label','评论');
      pickingNow.pick.setAttribute('aria-pressed','false');
      pickingNow.whole.hidden=true;
    }
    pickingNow=media;
    floating.hidden=true;
    if (media) {
      media.classList.add('picking');
      media.pick.title='取消点选';
      media.pick.setAttribute('aria-label','取消点选');
      media.pick.setAttribute('aria-pressed','true');
      media.whole.hidden=false;
    }
  }
  function mediaComment(media,e) {
    picking(null);
    const draft=address(media);
    if (!draft) return;
    const path=media.dataset.path;
    if (media.matches('.sound')) {
      draft.anchor={kind:'audio',path,title:media.dataset.title.slice(0,500)};
      return compose(draft);
    }
    if (media.matches('.chart')) {
      const hits=e ? media.hits?.(e) || [] : [];
      draft.anchor={kind:media.dataset.anchorKind,path,title:(media.dataset.title||path).slice(0,500)};
      if (hits.length===1) Object.assign(draft.anchor,hits[0]);
      return compose(draft,hits.length>1 ? hits : [],media.describeHit);
    }
    const img=media.querySelector('img');
    draft.anchor={kind:'image',path,title:(img?.alt||path).slice(0,500)};
    if (img && e?.detail && e.target===img) {
      const rect=img.getBoundingClientRect();
      draft.anchor.x=(e.clientX-rect.left)/rect.width;
      draft.anchor.y=(e.clientY-rect.top)/rect.height;
    }
    compose(draft);
  }
  function prepareArticles() {
    const area=drawer.open?$('drawer-content'):$('detail');
    if (pickingNow && (!address(pickingNow) || !pickingNow.getClientRects().length)) picking(null);
    for (const doc of area.querySelectorAll('article.md')) {
      const folded=doc.closest('details[data-item],details[data-archive-group]');
      if (folded && !folded.open) continue;
      const addr=address(doc);
      if (!addr) continue;
      const items=active.filter(q=>currentTarget(q)===addr.target && q.item===addr.item);
      if (items.length) rbReader.hydrate(doc);
      if (items.length && !doc.countButton) {
        doc.countButton=button('',()=>openList(doc.comments));
        doc.countButton.className='question-list';
        doc.after(doc.countButton);
      }
      doc.comments=items;
      if (doc.countButton) {
        doc.countButton.hidden=!items.length;
        const label='评论 '+items.length;
        if (doc.countButton.textContent!==label) doc.countButton.textContent=label;
      }
      for (const media of doc.querySelectorAll('.chart[data-path],.sound[data-path],.illustration[data-path]')) {
        if (media.pick) continue;
        media.pick=questionButton(()=>media.matches('.sound,[data-plugin="html"]')?mediaComment(media):picking(pickingNow===media?null:media));
        media.whole=button('评论整图',()=>mediaComment(media));
        media.whole.hidden=true;
        const frame=document.createElement('span');
        frame.className='comment-media';
        const controls=document.createElement('span');
        controls.className='media-actions';
        controls.append(media.pick,media.whole);
        media.before(frame);
        frame.append(controls,media);
      }
    }
  }
  document.addEventListener('keydown',e=>{
    if (e.altKey && e.key.toLowerCase()==='q' && !floating.hidden) {
      e.preventDefault();compose(captured);return;
    }
    if (!pickingNow) return;
    if (e.key==='Escape') {e.preventDefault();picking(null);}
    if (e.key==='Enter' && e.target.matches('.chart .ec-view')) {
      e.preventDefault();e.target.click();
    }
  },true);
  document.addEventListener('click',e=>{
    const media=pickingNow;
    if (!media || media.pick.contains(e.target) || media.whole.contains(e.target)) return;
    if (!media.contains(e.target)) {picking(null);return;}
    e.preventDefault();e.stopImmediatePropagation();
    mediaComment(media,e);
  },true);

  function description(q) {
    const a=q.anchor;
    return [q.target || q.page, q.current_target && '现为 '+q.current_target, q.item && '附件 '+q.item, q.rev && 'rev '+q.rev,
      a.title || a.label, a.plot!==undefined && '子图 '+(a.plot+1), a.kind==='image' && a.x!=null && Math.round(a.x*100)+'% / '+Math.round(a.y*100)+'%', a.quote, q.chart_value, a.kind==='line' && a.series && (a.series+' · '+a.axis+' '+a.x+' · '+(a.metric||'值')+' '+a.value)]
      .filter(Boolean).join(' · ');
  }
  function paragraph(parent,text) {
    const p=document.createElement('p');p.textContent=text;parent.append(p);return p;
  }
  function compose(draft,hits=[],describeHit) {
    if (!draft || rbReader.starter) return;
    floating.hidden=true;
    const panel=dialog('评论');
    paragraph(panel.body,description(draft));
    if (describeHit && (draft.anchor.index!==undefined||draft.anchor.plot!==undefined)) paragraph(panel.body,describeHit(draft.anchor));
    const form=document.createElement('form');
    panel.body.append(form);
    const series = hits.length && choice(form,'选择采样点','point',['整图',...hits.map(describeHit || (p=>p.series+' · '+p.value))]);
    const input=control(form,'评论',{type:'textarea',required:true,limit:2000});
    const actions=bar();
    const save=document.createElement('button');
    save.className='action-button primary-action';save.textContent='保存评论';
    actions.append(button('取消',()=>panel.el.close()),save);form.append(actions);input.focus();
    let previous,request_id;
    form.onsubmit=async event=>{
      event.preventDefault();
      const anchor={...draft.anchor,...(series && hits[series.selectedIndex-1])};
      const body={...draft,anchor,question:input.value};
      if (JSON.stringify(body)!==previous) {request_id=crypto.randomUUID();previous=JSON.stringify(body);}
      save.disabled=true;
      try {
        await post('add',{...body,request_id});
        panel.el.close();getSelection().removeAllRanges();await reload();
      } catch(error) {panel.error.textContent=error.message;save.disabled=false;}
    };
  }

  function matchText(root,a) {
    const {text,nodes}=textMap(root);
    const matches=[];
    for (let i=text.indexOf(a.quote);i>=0;i=text.indexOf(a.quote,i+1)) matches.push(i);
    const unique=matches.length===1 && !a.repeated ? matches :matches.filter(i=>
      text.slice(0,i).endsWith(a.prefix||'') && text.slice(i+a.quote.length).startsWith(a.suffix||''));
    if (unique.length!==1) return;
    const begin=unique[0], end=begin+a.quote.length;
    const first=nodes.find(n=>n.start+n.node.length>begin);
    const last=nodes.find(n=>n.start+n.node.length>=end);
    if (!first || !last) return;
    const range=new Range();
    range.setStart(first.node,begin-first.start);range.setEnd(last.node,end-last.start);
    return {el:first.node.parentElement,range};
  }
  const currentTarget = q => q.current_target || q.target;
  function locate(q) {
    const a=q.anchor;
    if (drawer.hasAttribute('data-historical') || q.replaced || q.changed) return;
    const area = drawer.open ? $('drawer-content') : $('detail');
    const inside=el=>owner(el)===currentTarget(q) && itemOf(el)===q.item;
    const root=[...area.querySelectorAll('article.md')].find(inside);
    if (!root) return;
    if (a.kind==='text') return matchText(root,a);
    const media=[...root.querySelectorAll('[data-path]')].filter(el=>inside(el) && el.dataset.path===a.path);
    if (media.length!==1) return;
    const el=media[0];
    return {el,position:()=>{
      if (a.kind==='audio') return el.getBoundingClientRect();
      if (a.kind==='line' || a.kind==='chart') return el.locate?.(a);
      const rect=el.querySelector('img')?.getBoundingClientRect();
      if (rect) return {right:rect.left+rect.width*(a.x??1),top:rect.top+rect.height*(a.y??0)};
    }};
  }
  function schedule() {
    if (!frame) frame=requestAnimationFrame(paint);
  }
  function paint() {
    frame=null;
    prepareArticles();
    markers.splice(0).forEach(node=>node.remove());
    const ranges=[],groups=new Map(),changed=[];
    for (const q of active) {
      const spot=locate(q);
      if (!spot) {
        if (currentTarget(q)?.split('/')[0]===rbReader.page.selected) changed.push(q);
        continue;
      }
      const {el,range,position}=spot;
      if (!el.getClientRects().length || (!drawer.open && el.closest('dialog'))) continue;
      if (range) ranges.push(range);
      const rect=position ? position() : range ? [...range.getClientRects()].at(-1) : el.getBoundingClientRect();
      if (!rect) continue;
      const x=Math.round(rect.right),y=Math.round(rect.top);
      const key=x+':'+y;
      if (!groups.has(key)) groups.set(key,{x,y,questions:[]});
      groups.get(key).questions.push(q);
    }
    if (CSS.highlights) CSS.highlights.set('questions',new Highlight(...ranges));
    const parent=drawer.open?drawer:$('detail');
    const bounds=parent.getBoundingClientRect();
    for (const {x,y,questions} of groups.values()) {
      const mark=button(String(questions.length),()=>openList(questions));
      mark.className='question-mark';
      mark.setAttribute('aria-label','查看此处 '+questions.length+' 条评论');
      mark.style.left=Math.max(1,Math.min(parent.clientWidth-24,x-bounds.left+3))+'px';
      mark.style.top=(y-bounds.top+parent.scrollTop-9)+'px';
      parent.append(mark);markers.push(mark);
    }
    if (changed.length && !drawer.open && rbReader.page.mode==='records') {
      const stale=button('原文已变化 · '+changed.length+' 条评论',()=>openList(changed));
      stale.classList.add('q-changed');
      $('detail').append(stale);markers.push(stale);
    }
  }
  function reveal(q) {
    if (drawer.open) drawer.close();
    if (q.target) {
      history.pushState(null,'',url(currentTarget(q),{report:q.item}));
      route();
    }
    const spot=locate(q);
    if (!spot) {original(q);return;}
    for (let el=spot.el;el;el=el.parentElement) if (el.tagName==='DETAILS') el.open=true;
    spot.el.scrollIntoView({block:'center'});
    spot.el.animate([{backgroundColor:'#ffe3a5'},{backgroundColor:'transparent'}],{duration:1800});
    schedule();
  }
  async function original(q) {
    const panel=dialog('查看原版 · '+q.id);
    paragraph(panel.body,description(q));
    if (!q.target) return;
    const params=new URLSearchParams({id:q.target,rev:q.rev,project:q.project});
    if (q.item) params.set('item',q.item);
    try {
      const doc=await api('/api/document?'+params);
      if (doc.attachment) {
        const {name,description,location,path}=doc.attachment;
        for (const value of [name,description,location,path]) if (value) paragraph(panel.body,value);
        return;
      }
      const area=document.createElement('article');
      area.className='md';
      area.innerHTML=renderMarkdown(doc.markdown || doc.summary || '',q.target,false,doc);
      panel.body.append(area);
      area.querySelectorAll('details').forEach(el=>el.open=true);
      const figure=[...area.querySelectorAll('[data-path]')].find(el=>el.dataset.path===q.anchor.path);
      figure?.scrollIntoView({block:'center'});
    } catch(error) {panel.error.textContent=error.message;}
  }
  const comments = args => post('list',{kind:'comment',...args}).then(r=>r.comments);
  function conversation(card,q,actions) {
    const messages=document.createElement('div');
    card.append(messages);
    let revision=0;
    const read=async()=>{
      const token=++revision;
      const [current]=await comments({project:q.project,id:q.id,status:'全部'});
      if (token!==revision) return;
      messages.replaceChildren();
      if (!current) return;
      for (const reply of current.replies) {
        paragraph(messages,(reply.by==='agent'?'Agent':'我')+' · '+reply.created_at.replace('T',' ').slice(0,16)).className='muted';
        paragraph(messages,reply.text).className='comment-message';
      }
      if (current.removed_at || current.deleted) actions.replaceChildren();
    };
    read().catch(e=>paragraph(messages,e.message));
    if (q.removed_at || q.deleted) return;
    const form=document.createElement('form');
    const input=control(form,'回复 '+q.id,{type:'textarea',required:true,limit:2000});
    const error=paragraph(form,'');
    error.className='form-error';
    const send=button('发送',()=>form.requestSubmit(),true);
    form.append(send);
    form.hidden=true;
    card.append(form);
    actions.append(button('回复',()=>{form.hidden=!form.hidden;if(!form.hidden)input.focus();}));
    let previous,request_id;
    form.onsubmit=async e=>{
      e.preventDefault();
      if (send.disabled) return;
      const text=input.value;
      if (text!==previous) {request_id=crypto.randomUUID();previous=text;}
      send.disabled=input.disabled=true;
      error.textContent='';
      try {
        await post('reply',{project:q.project,id:q.id,request_id,text});
        previous=undefined;
        input.value='';
        await read();
        form.hidden=true;
      } catch (e) {error.textContent=e.message;}
      finally {send.disabled=input.disabled=false;}
    };
  }
  async function openList(group) {
    const panel=dialog(group?'此处评论':'评论');
    const all=group ? null : control(panel.body,'含已撤下',{type:'checkbox'});
    const area=document.createElement('div');
    panel.body.append(area);
    let generation=0;
    const display=async()=>{
      const token=++generation;
      try {
        const status=all?.checked?'全部':'待处理';
        const items=group || (project()?await comments({...scope(),status}):[]);
        const old=group?[]:(await post('list',{...scope(),status})).questions.filter(q=>!items.some(c=>c.id===q.id));
        if (token!==generation) return;
        area.replaceChildren();
        if (!items.length && !old.length) paragraph(area,'暂无评论');
        for (const q of [...items,...old]) {
          if (q===old[0]) paragraph(area,'历史评论');
          const card=document.createElement('section');card.className='review';
          paragraph(card,q.id+' · 我 · '+q.created_at.replace('T',' ').slice(0,16)+(q.deleted?' · 已删除':''));
          paragraph(card,description(q)+(q.replaced?(q.anchor.kind==='audio'?' · 原音频已更新':' · 原图已更新'):q.changed?' · 原文已变化':'')).className='muted';
          paragraph(card,q.text || q.question).className='comment-message';
          const actions=bar();
          if (q.text) {
            conversation(card,q,actions);
            if (!q.removed_at && !q.deleted && !q.changed && !q.replaced)
              actions.append(button('定位',()=>{panel.el.close();reveal(q);}));
          }
          if (q.target) actions.append(button('查看原版',()=>original(q)));
          if (q.removed_at) paragraph(card,'已撤下 · '+q.removed_at.replace('T',' ').slice(0,16));
          else {
            const id=crypto.randomUUID();
            const remove=button('×',async()=>{
              remove.disabled=true;
              try {
                await post('remove',{id:q.id,request_id:id});
                card.remove();await reload();
                if (!area.querySelector('section')) panel.el.close();
              } catch(error) {remove.disabled=false;panel.error.textContent=error.message;}
            });
            remove.setAttribute('aria-label','撤下此评论，历史保留');
            actions.append(remove);
          }
          card.append(actions);area.append(card);
        }
      } catch(error) {panel.error.textContent=error.message;}
    };
    if (all) all.onchange=display;
    await display();
  }
  async function reload() {
    const token=++serial;
    picking(null);
    toolbar.hidden=rbReader.starter;
    active=[];schedule();
    if (rbReader.starter) return;
    try {
      const items=project()?await comments(scope()):[];
      if (token!==serial) return;
      active=items;
      list.textContent='评论'+(active.length?' '+active.length:'');
      schedule();
    } catch(error) {list.textContent='评论 · 读取失败';}
  }

  window.addEventListener('resize',schedule);
  document.addEventListener('toggle',schedule,true);
  // Markers scroll with their article. Only nested scrollers (e.g. tables) move anchors within it.
  for(const area of [$('detail'),drawer]){
    area.addEventListener('scroll',e=>{if(e.target!==area){floating.hidden=true;schedule();}},true);
  }
  document.addEventListener('load',e=>{if (e.target.tagName==='IMG') schedule();},true);
  document.addEventListener('chartdraw',schedule);
  drawer.addEventListener('close',schedule);
  new ResizeObserver(schedule).observe($('detail'));
  // Inline deletions can shift a quote without changing the article height.
  new MutationObserver(schedule).observe($('detail'),{attributeFilter:['class']});
  new MutationObserver(schedule).observe($('list'),{childList:true});
  return {reload,schedule};
}
