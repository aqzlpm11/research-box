  // The toolbar, overlays and question history are only installed by the live WebUI.
  function installQuestions() {
    const endpoint = '/api/owner/questions/';
    const post = (action, body) => api(endpoint + action, body);
    function questionButton(handler) {
      const el = button('', handler);
      el.className = 'question-icon';
      el.title = '标问题';
      el.setAttribute('aria-label',el.title);
      el.innerHTML = '<svg aria-hidden="true" width="16" height="16" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round">'+
        '<path d="M5 3h10a3 3 0 0 1 3 3v6a3 3 0 0 1-3 3H9l-5 3v-3a3 3 0 0 1-2-3V6a3 3 0 0 1 3-3Z"/><path d="M7 9h6m-3-3v6"/></svg>';
      return el;
    }
    const toolbar = bar();
    toolbar.className = 'question-tools';
    const ask = questionButton(() => picking(!pickingNow));
    const list = button('问题', () => openList());
    list.className = 'question-list';
    toolbar.append(ask,list);
    $('stamp').before(toolbar);
    const drawerAsk = questionButton(() => picking(!pickingNow));
    $('drawer-close').before(drawerAsk);
    const floating = questionButton(() => compose(captured));
    floating.classList.add('question-float');
    floating.title = '标问题 (Alt+Q)';
    floating.onpointerdown = e => e.preventDefault();
    floating.hidden = true;
    let captured, pickingNow = false, active = [], serial = 0, frame;
    const markers = [];
    const page = () => mode === 'inbox' ? '工具改进建议' : trash ? '回收站' : tab === 'A' ? '资产' : '实验';
    const project = () => mode === 'inbox' ? '' : projectFilter || '';
    const scope = () => project() ? {project:project()} : {page_only:true};
    const lookup = key => byId[key?.split('/')[0]];
    const outside = 'button,input,textarea,select,.chart,.illustration,.question-mark,.question-float,.q-changed';
    const owner = el => el.closest('[data-record]')?.dataset.record;
    const itemOf = el => Number(el.closest('[data-item]')?.dataset.item) || undefined;
    const rootFor = el => el.closest('article.md,[data-item],[data-record]');
    const labelOf = el => el.getAttribute('aria-label') || el.closest('section')?.querySelector('h2')?.textContent || '';
    function address(el) {
      const key = owner(el), record = lookup(key);
      if (!record?.project || !key || mode !== 'records' || !/^[EA]/.test(key))
        return {project:project(),page:page()};
      return {target:key,project:record.project,rev:record.rev,item:itemOf(el)};
    }
    function region(el) {
      if (el.matches('.place-address')) return 'location';
      if (el.closest('#list')) return 'directory';
      if (el.closest('article.md')) return 'markdown';
      if (el.closest('#record-title,#drawer-title')) return 'title';
      return 'details';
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
      if (!root || root !== rootFor(end) || !address(start).target)
        return {project:project(),page:page(),anchor:{kind:'page',quote:range.toString().slice(0,1000)}};
      const {nodes,text} = textMap(root);
      const segments = nodes.filter(n=>range.intersectsNode(n.node));
      if (!segments.length) return;
      const first = segments[0], last = segments.at(-1);
      const a = first.start+(range.startContainer===first.node ? range.startOffset : 0);
      const b = last.start+(range.endContainer===last.node ? range.endOffset : last.node.length);
      const quote=text.slice(a,b);
      if (!quote.trim()) return;
      const repeated=text.indexOf(quote)!==text.lastIndexOf(quote);
      return {...address(start),anchor:{kind:'text',region:region(start),quote,repeated,
        prefix:text.slice(Math.max(0,a-32),a),suffix:text.slice(b,b+32)}};
    }
    document.addEventListener('selectionchange',()=>{
      floating.hidden = true;
      const sel = getSelection();
      if (!sel.rangeCount || sel.isCollapsed || pickingNow || data.starter) return;
      const range = sel.getRangeAt(0);
      const el = range.commonAncestorContainer;
      const host = el.nodeType===1 ? el : el.parentElement;
      if (!host.closest('main,#drawer-content') || host.closest('form,dialog:not(.asset-drawer),.chart') ||
          document.querySelector('dialog[open]:not(.asset-drawer)')) return;
      captured = excerpt(range);
      if (!captured) return;
      const rect = range.getBoundingClientRect();
      const parent = drawer.open ? drawer : document.body;
      if (floating.parentNode !== parent) parent.append(floating);
      floating.hidden = false;
      floating.style.left = Math.min(innerWidth-34,Math.max(6,rect.left))+'px';
      floating.style.top = Math.max(4,Math.min(innerHeight-34,rect.top>36?rect.top-33:rect.bottom+4))+'px';
    });

    const fields = '.place-address,td,th,h1,h2,h3,summary,.state,.version,.id,li,p,pre,button,a';
    function field(el) {
      const cell = el.closest('td,th');
      const row = cell?.closest('tr');
      const label = cell ? (row.querySelector('th') || cell.closest('table').querySelector('thead tr')?.cells[cell.cellIndex])?.textContent :
        el.getAttribute('aria-label') || el.tagName;
      const readable = node => {
        if (!node) return '';
        const copy = node.cloneNode(true);
        copy.querySelectorAll('button,details,.chart,.illustration').forEach(child=>child.remove());
        return copy.textContent.trim();
      };
      return {kind:'field',region:region(el),label:(label || '字段').slice(0,200),
        quote:(readable(el) || label || '字段').slice(0,1000),
        row:readable(row).slice(0,500)};
    }
    function picking(on) {
      pickingNow = on;
      floating.hidden = true;
      document.body.classList.toggle('asking',on);
      for (const b of [ask,drawerAsk]) {
        b.setAttribute('aria-pressed',String(on));
        b.title = on ? '取消点选' : '标问题';
        b.setAttribute('aria-label',b.title);
      }
      if (on) {
        document.querySelectorAll('#detail :is(td,th,p,h1,h2,li,img),#drawer-content :is(td,p,img)').forEach(el=>{
          if (!el.hasAttribute('tabindex')) {el.tabIndex=0;el.dataset.pick='';}
        });
      } else document.querySelectorAll('[data-pick]').forEach(el=>{el.removeAttribute('tabindex');delete el.dataset.pick;});
    }
    document.addEventListener('keydown',e=>{
      if (e.altKey && e.key.toLowerCase()==='q' && !floating.hidden) {
        e.preventDefault();compose(captured);return;
      }
      if (!pickingNow) return;
      if (e.key==='Escape') {e.preventDefault();picking(false);}
      if (e.key==='Enter' && e.target.matches('[data-pick],.chart canvas')) {
        e.preventDefault();e.target.click();
      }
    },true);
    document.addEventListener('click',e=>{
      if (!pickingNow || ask.contains(e.target) || drawerAsk.contains(e.target)) return;
      e.preventDefault();e.stopImmediatePropagation();
      const el = e.target;
      picking(false);
      const draft = address(el);
      const media = el.closest('.chart,.illustration');
      if (media && draft.target) {
        const path = media.dataset.path;
        if (media.matches('.chart')) {
          const chart=media.dataset.plugin!=='line';
          const hits = chart || el.matches('canvas') ? media.hits?.(e) || [] : [];
          draft.anchor = {kind:chart?'chart':'line',path,title:media.dataset.title.slice(0,500)};
          if (hits.length===1) Object.assign(draft.anchor,hits[0]);
          return compose(draft,hits.length>1 ? hits : [],media.describeHit);
        }
        const img = media.querySelector('img');
        draft.anchor = {kind:'image',path,title:img?.alt||path};
        if (img && e.detail && el===img) {
          const rect = img.getBoundingClientRect();
          draft.anchor.x = (e.clientX-rect.left)/rect.width;
          draft.anchor.y = (e.clientY-rect.top)/rect.height;
        }
      } else if (draft.target && el.closest(fields)) {
        draft.anchor = field(el.closest('.place-address,td,th') || el.closest(fields));
      } else {
        const control = el.closest('button,a,label');
        return compose({page:page(),project:project(),anchor:{kind:'page',
          label:(control?.textContent || labelOf(el) || page()).trim().slice(0,200) || page()}});
      }
      compose(draft);
    },true);

    function description(q) {
      const a=q.anchor;
      return [q.target || q.page, q.current_target && '现为 '+q.current_target, q.item && '附件 '+q.item, q.rev && 'rev '+q.rev,
        a.title || a.label, a.quote, q.chart_value, a.kind==='line' && a.series && (a.series+' · '+a.axis+' '+a.x+' · '+(a.metric||'值')+' '+a.value)]
        .filter(Boolean).join(' · ');
    }
    function paragraph(parent,text) {
      const p=document.createElement('p');p.textContent=text;parent.append(p);return p;
    }
    function compose(draft,hits=[],describeHit) {
      if (!draft || data.starter) return;
      floating.hidden=true;
      const panel=dialog('标问题');
      paragraph(panel.body,description(draft));
      if (describeHit && draft.anchor.index!==undefined) paragraph(panel.body,describeHit(draft.anchor));
      const form=document.createElement('form');
      panel.body.append(form);
      const series = hits.length && choice(form,'选择采样点','point',['整图',...hits.map(describeHit || (p=>p.series+' · '+p.value))]);
      const input=control(form,'问题',{type:'textarea',required:true,limit:2000});
      const actions=bar();
      const save=document.createElement('button');
      save.className='action-button primary-action';save.textContent='保存问题';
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
      if (q.replaced) return;
      if (!q.target) {
        if (q.page!==page()) return;
        const matches=[...document.querySelectorAll('header button,aside button,main a')].filter(el=>el.textContent.trim()===a.label);
        return {el:matches.length===1 ? matches[0] : list};
      }
      const area = a.region==='directory' ? $('list') : drawer.open ? $('drawer-content') : $('detail');
      const record=[area,...area.querySelectorAll('[data-record]')].find(el=>el.dataset.record===currentTarget(q));
      if (!record) return;
      const root=q.item && itemOf(record)!==q.item ? record.querySelector('[data-item="'+q.item+'"]') : record;
      if (!root) return;
      const inside=el=>owner(el)===currentTarget(q) && itemOf(el)===q.item;
      if (a.kind==='text') {
        const doc=a.region==='markdown' ? [...root.querySelectorAll('article.md')].find(inside) : root;
        return doc && matchText(doc,a);
      }
      if (a.kind==='field') {
        const candidates=[root,...root.querySelectorAll(fields)].filter(el=>el.matches(fields)).filter(el=>{
          if (!inside(el) || el.closest('.chart,.illustration,.q-changed')) return false;
          const actual=field(el);
          return actual.region===a.region && actual.label===a.label && actual.quote===a.quote && actual.row===a.row;
        });
        if (candidates.length===1) return {el:candidates[0]};
        return;
      }
      const media=[...root.querySelectorAll('[data-path]')].filter(el=>inside(el) && el.dataset.path===a.path);
      if (!media.length) return;
      const el=media[0];
      return {el,position:()=>{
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
      markers.splice(0).forEach(node=>node.remove());
      const ranges=[],groups=new Map(),changed=[];
      for (const q of active) {
        const spot=locate(q);
        if (!spot) {
          if (currentTarget(q)?.split('/')[0]===selected && q.anchor.region!=='directory') changed.push(q);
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
      const parent=drawer.open?drawer:document.body;
      const bounds=parent.getBoundingClientRect();
      for (const {x,y,questions} of groups.values()) {
        const mark=button(String(questions.length),()=>openList(questions));
        mark.className='question-mark';
        mark.setAttribute('aria-label','查看此处 '+questions.length+' 个问题');
        mark.style.left=Math.max(1,Math.min(bounds.width-23,x-bounds.left+3))+'px';
        mark.style.top=(y-bounds.top+parent.scrollTop-9)+'px';
        parent.append(mark);markers.push(mark);
      }
      if (changed.length && !drawer.open && mode==='records') {
        const stale=button('原文已变化 · '+changed.length+' 个问题',()=>openList(changed));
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
    async function openList(group) {
      const panel=dialog(group?'此处的问题':'页面问题');
      const all=group ? null : control(panel.body,'含已撤下',{type:'checkbox'});
      const area=document.createElement('div');
      panel.body.append(area);
      const display=async()=>{
        try {
          const items=group || (await post('list',{...scope(),status:all.checked?'全部':'待处理'})).questions;
          area.replaceChildren();
          if (!items.length) paragraph(area,'暂无问题');
          for (const q of items) {
            const card=document.createElement('section');card.className='review';
            paragraph(card,q.id+' · '+q.created_at.replace('T',' ').slice(0,16)+(q.deleted?' · 已删除':''));
            paragraph(card,description(q)+(q.replaced?' · 原图已更新':'')).className='muted';
            paragraph(card,q.question);
            const actions=bar();
            if (!q.removed_at && !q.deleted) actions.append(button('定位',()=>{panel.el.close();reveal(q);}));
            if (q.target) actions.append(button('查看原版',()=>original(q)));
            if (q.removed_at) paragraph(card,'已撤下 · '+q.removed_at.replace('T',' ').slice(0,16));
            else {
              const id=crypto.randomUUID();
              const remove=button('×',async()=>{
                remove.disabled=true;
                try {
                  await post('remove',{id:q.id,request_id:id});
                  card.remove();await reload();
                  if (!area.children.length) panel.el.close();
                } catch(error) {remove.disabled=false;panel.error.textContent=error.message;}
              });
              remove.setAttribute('aria-label','撤下此问题，历史保留');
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
      toolbar.hidden=data.starter;
      drawerAsk.hidden=data.starter;
      active=[];schedule();
      if (data.starter) return;
      try {
        const result=await post('list',scope());
        if (token!==serial) return;
        active=result.questions;
        list.textContent='问题'+(active.length?' '+active.length:'');
        schedule();
      } catch(error) {list.textContent='问题 · 读取失败';}
    }
    window.rbQuestions={reload,schedule};
    window.addEventListener('resize',schedule);
    document.addEventListener('toggle',schedule,true);
    document.addEventListener('scroll',e=>{if (e.target!==document && e.target!==drawer) schedule();},true);
    document.addEventListener('load',e=>{if (e.target.tagName==='IMG') schedule();},true);
    document.addEventListener('chartdraw',schedule);
    drawer.addEventListener('close',schedule);
    new ResizeObserver(schedule).observe($('detail'));
    new MutationObserver(schedule).observe($('list'),{childList:true});
  }
  installQuestions();
