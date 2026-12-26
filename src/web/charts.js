  // Shared viewport for categorical charts, matrices and point clouds. All identities
  // use original indices, even when a series is hidden or the viewport changes.
  function researchChart(host, data, defaultX, defaultY) {
    const kind = host.dataset.plugin;
    const heat = kind === 'heatmap', scatter = kind === 'scatter', hist = kind === 'histogram';
    const box = kind === 'boxplot';
    const x = data.x || defaultX, y = data.y || defaultY, metric = data.metric || '值';
    const palette = ['#007863','#b64a24','#6250ae','#986806','#2273ac','#a33d7b'];
    const series = Object.entries(data.series || {}).map(([name, values], n) =>
      ({name, values, color:palette[n % palette.length], visible:true}));
    const labels = data.categories || data.columns || data.edges || [];
    const count = labels.length - Number(hist);
    const node = (tag, cls, text) => {
      const el = document.createElement(tag);
      if (cls) el.className = cls;
      if (text !== undefined) el.textContent = text;
      return el;
    };
    const head = node('span','chart-head');
    head.append(node('strong','',host.dataset.title));
    const legend = node('span','chart-legend');
    const plot = node('span','chart-plot');
    const viewport = node('span','chart-scroll');
    const surface = node('span','chart-surface');
    const canvas = node('canvas');
    const ctx = canvas.getContext('2d');
    canvas.tabIndex = 0;
    canvas.setAttribute('aria-label',host.dataset.title+'，展开查看数据可读取原值');
    const tip = node('output','chart-tip chart-values');
    tip.hidden = true;
    surface.append(canvas);
    viewport.append(surface);
    plot.append(viewport,tip);
    const download = node('a','chart-action','↓');
    download.download = host.dataset.path.split('/').pop();
    download.href = host.dataset.src;
    download.title = '下载原始数据';
    download.setAttribute('aria-label',download.title);
    const zoomReset = button('↺',()=>{zoom=null;render();});
    zoomReset.title = '还原缩放';
    zoomReset.setAttribute('aria-label',zoomReset.title);
    zoomReset.className = 'chart-action';
    if (scatter) {
      head.append(node('small','','拖动框选缩放'),zoomReset);
    }
    head.append(download);
    const table = node('details','chart-data');
    table.append(node('summary','','查看数据'));
    host.replaceChildren(head,legend,plot,table);

    const interval = i => '['+labels[i]+', '+labels[i+1]+(i===count-1?']':')');
    const five = ['下须','Q1','中位数','Q3','上须'];
    function describe({index:i, column:j, series:name}) {
      if (heat) return [y+' '+data.rows[i], x+' '+labels[j], metric+' '+(data.values[i][j] ?? '缺失')];
      const v=data.series[name][i];
      if (scatter) return [name, v[2] || '#'+(i+1), x+' '+v[0], y+' '+v[1]];
      const value = box && v ? v.map((n,k)=>five[k]+' '+n).join(' / ') : (v ?? '缺失');
      return [name,x+' '+(hist ? interval(i) : labels[i]),y+' '+value];
    }
    host.describeHit = a => describe(a).join(' · ');

    // Page the table by observation, so a wide matrix never allocates an entire row of DOM.
    const lengths = heat ? [] : series.map(s=>s.values.length);
    const total = heat ? data.rows.length*count : lengths.reduce((a,b)=>a+b,0);
    let offset=0;
    function tablePage() {
      const grid=node('table','compact'), controls=bar();
      const prev=button('上一页',()=>{offset-=20;tablePage();});
      const next=button('下一页',()=>{offset+=20;tablePage();});
      const end=Math.min(total,offset+20);
      prev.disabled=!offset;
      next.disabled=end===total;
      controls.append(prev, (offset+1)+'–'+end+' / '+total,next);
      let group=0, base=0;
      for (let n=offset;n<end;n++) {
        while (!heat && n>=base+lengths[group]) base+=lengths[group++];
        const a=heat ? {index:Math.floor(n/count),column:n%count} : {series:series[group].name,index:n-base};
        const value=heat ? data.values[a.index][a.column] : data.series[a.series][a.index];
        const row=grid.insertRow();
        if (value!==null) row.chartAnchor=a;
        for (const part of describe(a)) row.insertCell().textContent=part;
      }
      table.replaceChildren(table.firstChild,controls,grid);
    }
    table.ontoggle=()=>{if (table.open) tablePage();};

    let low=Infinity, high=-Infinity, xmin=Infinity, xmax=-Infinity;
    function include(v) { if (v!==null) {low=Math.min(low,v); high=Math.max(high,v);} }
    if (heat) {
      for (const row of data.values) for (const v of row) include(v);
    } else {
      if (hist || kind==='bar') include(0);
      for (const s of series) for (const v of s.values) {
        if (scatter) {
          xmin=Math.min(xmin,v[0]); xmax=Math.max(xmax,v[0]); include(v[1]);
        } else if (box && v) {include(v[0]);include(v[4]);}
        else include(v);
      }
    }
    let highlighted, zoom, drag, selectedCell;
    let width,height,left,top,bottom,right,dx,dy,marks=[],X,Y,unX,unY;
    const clamp=(v,a,b)=>Math.max(a,Math.min(b,v));
    const tick=v=>Number(v.toPrecision(4)).toString();
    const range=(a,b)=>a===b ? [a-(Math.abs(a)*.1||1),b+(Math.abs(b)*.1||1)] : [a,b];
    function mark(a,cx,cy,w,h) {marks.push({a,cx,cy,w,h});}
    function line(x1,y1,x2,y2,color) {
      ctx.strokeStyle=color;ctx.beginPath();ctx.moveTo(x1,y1);ctx.lineTo(x2,y2);ctx.stroke();
    }
    function text(value,cx,cy,align='center',color='#536762',max=width) {
      ctx.textAlign=align;ctx.fillStyle=color;ctx.fillText(String(value),cx,cy,max);
    }
    const active=()=>series.filter(s=>s.visible);
    for (const s of series) {
      const item=button(s.name,()=>{
        s.visible=!s.visible;
        item.setAttribute('aria-pressed',String(s.visible));
        render();
      });
      item.setAttribute('aria-pressed','true');
      const swatch=node('span');
      swatch.style.borderTop='3px solid '+s.color;
      item.prepend(swatch);
      item.onpointerenter=e=>{if(e.pointerType!=='touch'){highlighted=s;render();}};
      item.onpointerleave=item.onblur=()=>{highlighted=null;render();};
      item.onfocus=()=>{if(item.matches(':focus-visible')){highlighted=s;render();}};
      legend.append(item);
    }
    const cellHeight=36;
    if (heat) {
      legend.append(node('span','',metric+'  '+low),node('span','heat-scale'),node('span','',high+' · 灰色为缺失'));
      const find=(name,options)=>{
        const field=node('input');
        field.type='search';field.placeholder=name;field.setAttribute('aria-label',name);
        legend.append(field);
        return ()=>options.indexOf(field.value.trim());
      };
      const row=find('查找行',data.rows), column=find('查找列',labels);
      const message=node('small');
      legend.append(button('定位',()=>{
        const i=row(),j=column();
        if (i<0 || j<0) {message.textContent='请输入完整行名和列名';return;}
        selectedCell={index:i,column:j};
        viewport.scrollTo(j*dx-width/2+left+dx/2,i*dy-height/2+top+dy/2);
        render();
        message.textContent=host.describeHit(selectedCell);
      }),message);
    }
    const measure=names=>names.reduce((m,v)=>Math.max(m,ctx.measureText(String(v)).width),0);
    ctx.font='12px system-ui';
    const labelWidth=measure(labels), rowWidth=heat ? measure(data.rows) : 0;
    function render() {
      if (!host.isConnected || !viewport.clientWidth) return;
      tip.hidden=true;
      marks=[];
      width=viewport.clientWidth;
      const groups=active();
      left=heat ? clamp(rowWidth+14,48,width*.4) : 62;
      right=width-18; top=30;
      const span=right-left;
      dx=scatter ? 0 : Math.max(span/count, hist ? 16 : Math.max(heat?60:groups.length*24,Math.min(labelWidth+24,320)));
      dy=heat ? clamp(195/data.rows.length,cellHeight,86) : 0;
      surface.style.width=Math.ceil(width+Math.max(0,count*dx-span))+'px';
      surface.style.height=heat ? Math.ceil(top+dy*data.rows.length+56)+'px' : '286px';
      viewport.style.height=heat ? Math.min(380,parseFloat(surface.style.height))+'px' : '286px';
      height=viewport.clientHeight;
      bottom=height-54;
      const scale=Math.min(2,devicePixelRatio||1);
      canvas.style.width=width+'px';canvas.style.height=height+'px';
      canvas.width=Math.round(width*scale);canvas.height=Math.round(height*scale);
      ctx.scale(scale,scale);ctx.font='12px system-ui';ctx.textBaseline='middle';
      const sx=viewport.scrollLeft, sy=viewport.scrollTop;
      const first=scatter?0:Math.floor(sx/dx), end=Math.min(count,Math.ceil((sx+span)/dx));
      const [a,b]=zoom?.x || range(xmin,xmax), [c,d]=zoom?.y || range(low,high);
      X=scatter ? v=>left+8+(v-a)/(b-a)*(span-16) : i=>left+i*dx-sx;
      Y=heat ? i=>top+i*dy-sy : v=>bottom-7-(v-c)/(d-c)*(bottom-top-14);
      unX=px=>a+(px-left-8)/(span-16)*(b-a);
      unY=py=>c+(bottom-7-py)/(bottom-top-14)*(d-c);
      text(y,4,12,'left');
      text(x,(left+right)/2,height-10);
      if (!heat) for(let i=0;i<=4;i++){
        const v=c+(d-c)*i/4;
        line(left,Y(v),right,Y(v),'#e1ebe6');
        text(tick(v),left-7,Y(v),'right','#536762',left-10);
      }
      if (scatter) {
        zoomReset.disabled=!zoom;
        for(let i=0;i<=4;i++){
          const v=a+(b-a)*i/4;
          text(tick(v),X(v),bottom+13,'center','#536762',Math.min(48,span/4));
        }
      } else {
        ctx.save();ctx.beginPath();ctx.rect(hist?0:left,bottom,hist?width:span,32);ctx.clip();
        const stride=hist ? Math.ceil((labelWidth+10)/dx) : 1;
        for(let i=first;i<end;i++) {
          if (!hist || !(i%stride)) text(labels[i],X(i+(hist?0:.5)),bottom+14,'center','#536762',dx*stride-6);
        }
        if (hist && end===count) text(labels[count],X(count),bottom+14,'center','#536762',32);
        ctx.restore();
      }
      if (heat) {
        for(let i=Math.floor(sy/dy);i<data.rows.length && Y(i)<bottom;i++){
          const cy=Y(i+.5);
          if(cy>=top && cy<=bottom) text(data.rows[i],left-7,cy,'right','#536762',left-10);
        }
      }
      ctx.save();ctx.beginPath();ctx.rect(left,top,span,bottom-top);ctx.clip();
      if (heat) {
        for(let i=Math.floor(sy/dy);i<data.rows.length && Y(i)<bottom;i++) {
          for(let j=first;j<end;j++) {
            const v=data.values[i][j];
            const t=high===low ? .55 : (v-low)/(high-low);
            ctx.fillStyle=v===null?'#e1e4e7':'hsl(166 53% '+(95-65*t)+'%)';
            ctx.fillRect(X(j),Y(i),dx-1,dy-1);
            const cx=X(j+.5),cy=Y(i+.5);
            text(v??'缺失',cx,cy,'center',v!==null&&t>.6?'white':'#213b36',dx-6);
            if(selectedCell?.index===i&&selectedCell.column===j) {
              ctx.strokeStyle='#ce632c';ctx.lineWidth=2;ctx.strokeRect(X(j)+2,Y(i)+2,dx-5,dy-5);
            }
            if(v!==null) mark({index:i,column:j},cx,cy,dx,dy);
          }
        }
      } else {
        if (kind==='bar'||hist) line(left,Y(0),right,Y(0),'#6a807a');
        groups.forEach((s,g)=>{
          ctx.globalAlpha=highlighted && highlighted.visible && s!==highlighted ? .2 : 1;
          ctx.fillStyle=s.color;ctx.lineWidth=2;
          if(scatter) {
            for(let i=0;i<s.values.length;i++){
              const [u,v]=s.values[i];
              if(u<a||u>b||v<c||v>d)continue;
              const cx=X(u),cy=Y(v);
              ctx.beginPath();ctx.arc(cx,cy,4.5,0,Math.PI*2);ctx.fill();
              mark({series:s.name,index:i},cx,cy,14,14);
            }
            return;
          }
          for(let i=first;i<end;i++){
            const value=s.values[i];
            if(value===null)continue;
            const step=Math.min(64,dx*.78/groups.length);
            const cx=X(i+.5)+(hist?0:(g-(groups.length-1)/2)*step);
            const w=hist?dx:step*.86;
            const anchor={series:s.name,index:i};
            if(box) {
              const [lo,q1,mid,q3,hi]=value.map(Y);
              line(cx,lo,cx,hi,s.color);
              for (const cy of [lo,hi]) line(cx-w*.28,cy,cx+w*.28,cy,s.color);
              ctx.fillStyle='#fff';ctx.fillRect(cx-w/2,q3,w,q1-q3);
              ctx.strokeStyle=s.color;ctx.strokeRect(cx-w/2,q3,w,q1-q3);
              ctx.fillStyle=s.color+'30';ctx.fillRect(cx-w/2,q3,w,q1-q3);
              line(cx-w/2,mid,cx+w/2,mid,'#153f38');
              mark(anchor,cx,(lo+hi)/2,w,Math.max(8,lo-hi));
            } else {
              const cy=Y(value),zero=Y(0);
              if(hist && series.length>1) {
                line(X(i),Y(i?s.values[i-1]:0),X(i),cy,s.color);
                line(X(i),cy,X(i+1),cy,s.color);
                if(i===count-1)line(X(i+1),cy,X(i+1),zero,s.color);
                mark(anchor,cx,cy,w,12);
              } else {
                ctx.fillRect(cx-w/2,Math.min(cy,zero),w,Math.max(1.5,Math.abs(cy-zero)));
                mark(anchor,cx,(cy+zero)/2,w,Math.max(7,Math.abs(cy-zero)));
              }
            }
          }
        });
      }
      ctx.restore();
      host.dispatchEvent(new Event('chartdraw',{bubbles:true}));
    }
    function coords(e) {
      const r=canvas.getBoundingClientRect();
      return [e.clientX-r.left,e.clientY-r.top];
    }
    function inside(px,py) {return px>=left&&px<right&&py>=top&&py<bottom;}
    function targets(px,py) {
      if(!inside(px,py))return [];
      return marks.filter(m=>Math.abs(m.cx-px)<=m.w/2 && Math.abs(m.cy-py)<=m.h/2).map(m=>m.a);
    }
    host.hits=e=>{
      const row=e.target.closest('tr');
      if(row?.chartAnchor)return [row.chartAnchor];
      return e.target===canvas && e.detail ? targets(...coords(e)) : [];
    };
    host.locate=a=>{
      if (a.index===undefined) return head.getBoundingClientRect();
      const m=marks.find(({a:p})=>p.index===a.index && p.column===a.column && p.series===a.series);
      if (!m || !inside(m.cx,m.cy)) return null;
      const r=canvas.getBoundingClientRect();
      return {right:r.left+m.cx,top:r.top+m.cy};
    };
    function hover(e) {
      const [px,py]=coords(e);
      tip.hidden=true;
      if(!inside(px,py))return;
      let lines=[];
      if (scatter) {
        const hits=targets(px,py);
        if(hits.length>1)lines.push(hits.length+' 个候选点');
        lines.push(...hits.slice(0,10).map(host.describeHit));
      } else {
        const col=Math.floor((px-left+viewport.scrollLeft)/dx);
        if(col>=count)return;
        if (heat) {
          const i=Math.floor((py-top+viewport.scrollTop)/dy);
          if(i<data.rows.length) lines.push(host.describeHit({index:i,column:col}));
        } else {
          lines=active().map(s=>host.describeHit({series:s.name,index:col}));
        }
      }
      if(!lines.length)return;
      tip.textContent=lines.join('\n');
      tip.hidden=false;
      tip.style.left=clamp(px+12+tip.offsetWidth<=width?px+12:px-12-tip.offsetWidth,0,width-tip.offsetWidth)+'px';
      tip.style.top=clamp(py+10,0,height-tip.offsetHeight)+'px';
    }
    const selection=node('span','chart-selection');
    selection.hidden=true;
    plot.append(selection);
    canvas.onpointermove=e=>{
      if (!drag) return hover(e);
      const [px,py]=coords(e);
      selection.hidden=false;
      Object.assign(selection.style,{left:Math.min(px,drag[0])+'px',top:Math.min(py,drag[1])+'px',
        width:Math.abs(px-drag[0])+'px',height:Math.abs(py-drag[1])+'px'});
    };
    canvas.onpointerleave=e=>{if(e.pointerType!=='touch')tip.hidden=true;};
    canvas.onpointerdown=e=>{
      if(!scatter || e.button!==0 || document.body.classList.contains('asking') || !inside(...coords(e)))return;
      drag=coords(e);tip.hidden=true;canvas.setPointerCapture(e.pointerId);
    };
    canvas.onpointercancel=()=>{drag=null;selection.hidden=true;};
    canvas.onpointerup=e=>{
      const start=drag;
      canvas.onpointercancel();
      const [px,py]=coords(e);
      if(!start || Math.abs(px-start[0])<6 || Math.abs(py-start[1])<6)return hover(e);
      const sorted=(a,b)=>[Math.min(a,b),Math.max(a,b)];
      zoom={x:sorted(unX(start[0]),unX(px)),y:sorted(unY(start[1]),unY(py))};
      render();
    };
    viewport.onscroll=render;
    const observer=new ResizeObserver(render);
    observer.observe(host);
    host.disposeChart=()=>observer.disconnect();
    render();
  }
