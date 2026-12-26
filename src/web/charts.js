  // Shared viewport for categorical charts, matrices and point clouds. All identities
  // use original indices, even when a series is hidden or the viewport changes.
  function researchChart(host, data, defaultX, defaultY) {
    const kind = host.dataset.plugin;
    const heat = kind === 'heatmap', scatter = kind === 'scatter', hist = kind === 'histogram';
    const line=kind==='line';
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
    viewport.style.maxHeight='306px';
    const surface = node('span','chart-surface');
    const view=node('span','ec-view');
    view.tabIndex=0;
    view.setAttribute('aria-label',host.dataset.title+'，展开查看数据可读取原值');
    const tip = node('output','chart-tip chart-values');
    tip.hidden = true;
    surface.append(view);
    viewport.append(surface);
    plot.append(viewport,tip);
    const download = node('a','chart-action','↓');
    download.download = host.dataset.path.split('/').pop();
    download.href = host.dataset.src;
    download.title = '下载原始数据';
    download.setAttribute('aria-label',download.title);
    const zoomReset = button('↺',()=>{zoom=null;render();});
    const state=line && lineControls(head,series,data.smooth||0,render);
    zoomReset.title = line?'还原全程':'还原缩放';
    zoomReset.setAttribute('aria-label',zoomReset.title);
    zoomReset.className = 'chart-action';
    if (scatter || line) {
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
      if (line) return [name,x+" "+v[0],y+" "+(v[1]??"缺失")];
      if (scatter) return [name, v[2] || '#'+(i+1), x+' '+v[0], y+' '+v[1]];
      const value = box && v ? v.map((n,k)=>five[k]+' '+n).join(' / ') : (v ?? '缺失');
      return [name,x+' '+(hist ? interval(i) : labels[i]),y+' '+value];
    }
    if(!line)host.describeHit = a => describe(a).join(' · ');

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
        if(line && value[1]!==null)row.chartAnchor={series:a.series,x:value[0],value:value[1],axis:x,metric:y};
        if(!line && value!==null)row.chartAnchor=a;
        for (const part of describe(a)) row.insertCell().textContent=part;
      }
      table.replaceChildren(table.firstChild,controls,grid);
    }
    table.ontoggle=()=>{if (table.open) tablePage();};

    let low=Infinity, high=-Infinity;
    if(heat)for(const row of data.values)for(const v of row)if(v!==null){
      low=Math.min(low,v); high=Math.max(high,v);
    }
    let highlighted,zoom,drag,selectedCell;
    const clamp=(v,a,b)=>Math.max(a,Math.min(b,v));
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
        viewport.scrollTo((j-Math.floor(columns.length/2))*dx,(i-Math.floor(rows.length/2))*dy);
        render();
        message.textContent=host.describeHit(selectedCell);
      }),message);
    }
    const chart=echarts.init(view,null,{renderer:'canvas'});
    const stepped=hist && series.length>1;
    const numeric=scatter || line || stepped;
    const height=290, top=30, bottom=height-56;
    const left=heat?82:58;
    let width,dx,dy,first,start,groups,columns,rows;
    const opacity=s=>highlighted?.visible && highlighted!==s ? .18 : 1;
    const px=i=>chart.convertToPixel({xAxisIndex:0},i);
    const py=v=>chart.convertToPixel({yAxisIndex:0},v);
    const unX=v=>chart.convertFromPixel({xAxisIndex:0},v);
    const unY=v=>chart.convertFromPixel({yAxisIndex:0},v);
    const inside=(a,b)=>a>=left-.1 && a<=width-22+.1 && b>=top-.1 && b<=bottom+.1;
    const selection=node('span','chart-selection'),cursor=node('span','chart-cursor');
    selection.hidden=cursor.hidden=true;
    plot.append(selection,cursor);
    function hide(){tip.hidden=cursor.hidden=true;}

    function makeSeries(range,span){
      if(line)return lineSeries(groups,state,range,opacity,span);
      if(heat){
        const cells=[];
        rows.forEach((_,i)=>columns.forEach((_,j)=>{
          const v=data.values[start+i][first+j];
          // ECharts omits NaN cells. Give missing tiles a fixed fill outside the visual map.
          const item={value:[j,i,v??low],visualMap:v!==null,label:{show:true,formatter:()=>String(v??'缺失'),
            color:v!==null && v>(low+high)/2?'white':'#244943',width:dx-4,overflow:'truncate'}};
          if(v===null)item.itemStyle={color:'#e5e7e8'};
          if(selectedCell?.index===start+i && selectedCell.column===first+j)
            item.itemStyle={...item.itemStyle,borderColor:'#cf7822',borderWidth:2};
          cells.push(item);
        }));
        return [{type:'heatmap',data:cells,itemStyle:{borderWidth:1,borderColor:'#fff'}}];
      }
      return groups.map(s=>{
        const style={color:s.color,opacity:opacity(s)};
        const base={name:s.name,itemStyle:style};
        if(scatter)return {...base,type:'scatter',symbolSize:9,data:s.values.map(([a,b])=>[a,b])};
        if(stepped)return {...base,type:'line',step:'end',showSymbol:false,lineStyle:style,
          data:labels.map((edge,i)=>[edge,s.values[Math.min(i,count-1)]])};
        const values=s.values.slice(first,first+columns.length);
        if(box)return {...base,type:'boxplot',itemStyle:{...style,borderColor:s.color,
          color:s.color+'40',borderWidth:2},data:values.map(v=>v??Array(5).fill('-'))};
        return {...base,type:'bar',barMinHeight:1,barWidth:hist?'100%':undefined,data:values};
      });
    }

    function render(){
      hide();
      if(chart.isDisposed() || !host.isConnected || !viewport.clientWidth)return;
      width=viewport.clientWidth;
      const span=width-left-22;
      groups=active();
      // Bound the raster and series size even for very wide tables and large matrices.
      const n=numeric?0:Math.min(count,Math.max(1,Math.floor(span/Math.max(64,series.length*14))));
      const m=heat?Math.min(data.rows.length,6):0;
      dx=n?span/n:1;dy=m?(bottom-top)/m:1;
      first=n?clamp(Math.round(viewport.scrollLeft/dx),0,count-n):0;
      start=m?clamp(Math.round(viewport.scrollTop/dy),0,data.rows.length-m):0;
      columns=labels.slice(first,first+n).map((v,i)=>hist?interval(first+i):v);
      rows=heat?data.rows.slice(start,start+m):[];
      surface.style.width=(width+(n?Math.ceil((count-n)*dx):0))+'px';
      surface.style.height=(height+(heat?Math.ceil((data.rows.length-m)*dy):0))+'px';
      view.style.width=width+'px';
      if(chart.getWidth()!==width)chart.resize({width,height});
      const axis={axisLine:{onZero:false},splitLine:{lineStyle:{color:'#e6eeea'}},
        axisLabel:{hideOverlap:true,overflow:'truncate',color:'#49635f'},nameTextStyle:{color:'#396258'}};
      const value=range=>({type:'value',scale:true,boundaryGap:['4%','4%'],min:range?.[0],max:range?.[1]});
      const range=line?lineRange(groups,zoom):zoom?.x;
      chart.setOption({animation:false,tooltip:{show:false},
        grid:{left,right:22,top,bottom:height-bottom,outerBoundsMode:'none'},
        xAxis:{...axis,name:x,nameLocation:'middle',nameGap:34,
          ...(numeric?value(range):{type:'category',data:columns}),
          axisLabel:{...axis.axisLabel,width:n?dx-3:70}},
        yAxis:{...axis,name:y,nameLocation:heat?'start':'end',nameGap:10,axisLabel:{...axis.axisLabel,width:left-10},
          ...(heat?{type:'category',inverse:true,data:rows}:line||scatter||box?value(zoom?.y):{type:'value'})},
        visualMap:heat?{show:false,min:low,max:high===low?low+1:high,dimension:2,
          inRange:{color:['#e5f5ef','#087361']}}:undefined,
        series:makeSeries(range,span).map(s=>({...s,progressive:0,emphasis:{disabled:true}}))
      },{notMerge:true});
      host.dispatchEvent(new Event('chartdraw',{bubbles:true}));
    }
    // Convert original identities to current viewport pixels, never persist layout indices.
    function position(a){
      const i=a.index;
      if(heat){
        if(i<start || a.column<first || i>=start+rows.length || a.column>=first+columns.length)return;
        return [px(a.column-first),py(i-start),dx/2,dy/2];
      }
      const g=groups.findIndex(s=>s.name===a.series);
      if(g<0)return;
      if(line)return [px(a.x),py(a.value),10,10];
      const v=groups[g].values[i];
      if(v==null)return;
      if(scatter)return [px(v[0]),py(v[1]),8,8];
      if(stepped)return [(px(labels[i])+px(labels[i+1]))/2,py(v),dxBucket(i),9];
      if(i<first || i>=first+columns.length)return;
      const rect=chart.getModel().getSeriesByIndex(g).getData().getItemLayout(i-first);
      if(!rect)return;
      if(box){
        const xs=rect.ends.map(p=>p[0]), min=Math.min(...xs), max=Math.max(...xs);
        return [(min+max)/2,py(v[2]),(max-min)/2,Math.max(6,Math.abs(py(v[4])-py(v[0])))];
      }
      return [rect.x+rect.width/2,rect.y+rect.height/2,Math.abs(rect.width)/2,Math.max(4,Math.abs(rect.height)/2)];
    }
    function dxBucket(i){return (px(labels[i+1])-px(labels[i]))/2;}
    host.locate=a=>{
      if(a.index===undefined && a.x===undefined)return head.getBoundingClientRect();
      const p=position(a);
      if(!p || !inside(...p))return null;
      const r=view.getBoundingClientRect();
      return {right:r.left+p[0],top:r.top+p[1]};
    };
    const coords=e=>{
      const rect=view.getBoundingClientRect();
      return [e.clientX-rect.left,e.clientY-rect.top];
    };
    function candidates(a,b,exact){
      if(!inside(a,b))return [];
      const hits=[];
      function add(anchor){
        const p=position(anchor);
        if(box && p){
          const v=data.series[anchor.series][anchor.index];
          if(b<py(v[4])-4 || b>py(v[0])+4)return;
        }
        if(p && inside(...p) && Math.abs(a-p[0])<=p[2] && Math.abs(b-p[1])<=p[3])hits.push(anchor);
      }
      if(line){
        state.index=nearestStep(state.steps,unX(a));
        for(const row of lineValues(groups,state,x,y))if(row.anchor)add(row.anchor);
      }else if(scatter){
        const min=unX(a-8),max=unX(a+8);
        for(const s of groups)s.values.forEach((v,index)=>{
          if(v[0]>=min && v[0]<=max)add({series:s.name,index});
        });
      }else{
        if(stepped && (unX(a)<labels[0] || unX(a)>labels[count]))return [];
        const col=stepped?clamp(Math.floor((unX(a)-labels[0])/(labels[1]-labels[0])),0,count-1):first+unX(a);
        if(heat){
          const index=start+unY(b);
          if(!exact || data.values[index]?.[col]!=null)hits.push({index,column:col});
        }else for(const s of groups){
          const anchor={series:s.name,index:col};
          if(exact)add(anchor);else hits.push(anchor);
        }
      }
      if(stepped && hits.length>1){
        const distance=h=>Math.abs(position(h)[1]-b);
        const nearest=Math.min(...hits.map(distance));
        return hits.filter(h=>distance(h)<=nearest+1);
      }
      return hits;
    }
    host.hits=e=>{
      const row=e.target.closest('tr');
      if(row?.chartAnchor)return [row.chartAnchor];
      if(!view.contains(e.target))return [];
      if(line && !e.detail)return lineValues(groups,state,x,y).map(r=>r.anchor).filter(Boolean);
      return candidates(...coords(e),true);
    };
    function show(lines,a,b){
      if(!lines.length)return hide();
      tip.textContent=lines.join('\n');
      tip.hidden=false;
      tip.style.left=clamp(a+12+tip.offsetWidth<=width?a+12:a-12-tip.offsetWidth,0,width-tip.offsetWidth)+'px';
      tip.style.top=clamp(b+10,0,height-tip.offsetHeight)+'px';
    }
    function readLine(b){
      const step=state.steps[state.index];
      if(step===undefined)return hide();
      const a=px(step);
      cursor.hidden=false;
      cursor.style.left=a+'px';
      const values=lineValues(groups,state,x,y);
      cursor.replaceChildren();
      values.forEach(({anchor},i)=>{
        if(!anchor)return;
        const dot=node('span','chart-dot');
        dot.style.top=(py(anchor.value)-top)+'px';
        dot.style.background=groups[i].color;
        cursor.append(dot);
      });
      show([x+' '+step+' · '+y+(state.weight?' · 原始 / 平滑':''),
        ...values.map(row=>row.text)],a,b);
    }
    function hover(a,b){
      if(!inside(a,b))return hide();
      const hits=candidates(a,b,false);
      if(line)return readLine(b);
      const lines=hits.slice(0,10).map(host.describeHit);
      if(scatter && hits.length>1)lines.unshift(hits.length+' 个候选点');
      show(lines,a,b);
    }
    chart.getZr().on('mousemove',e=>{if(!drag)hover(e.offsetX,e.offsetY);});
    view.onkeydown=e=>{
      if(e.key==='Escape')return hide();
      if(e.key==='Home'){e.preventDefault();zoom=null;render();return;}
      if(!line || !['ArrowLeft','ArrowRight'].includes(e.key))return;
      e.preventDefault();
      state.index=clamp(state.index+(e.key==='ArrowLeft'?-1:1),0,state.steps.length-1);
      readLine(top);
    };
    view.onblur=hide;
    view.onpointermove=e=>{
      if(!drag)return;
      const [a,b]=coords(e);
      selection.hidden=false;
      Object.assign(selection.style,{left:Math.min(a,drag[0])+'px',top:(line?top:Math.min(b,drag[1]))+'px',
        width:Math.abs(a-drag[0])+'px',height:(line?bottom-top:Math.abs(b-drag[1]))+'px'});
    };
    view.onpointerleave=e=>{if(e.pointerType!=='touch')hide();};
    view.onpointerdown=e=>{
      if(!(scatter||line) || e.button!==0 || document.body.classList.contains('asking') || !inside(...coords(e)))return;
      drag=coords(e);hide();view.setPointerCapture(e.pointerId);
    };
    view.onpointercancel=()=>{drag=null;selection.hidden=true;};
    view.onpointerup=e=>{
      const start=drag;
      view.onpointercancel();
      const [a,b]=coords(e);
      if(!start || Math.abs(a-start[0])<6 || (!line && Math.abs(b-start[1])<6))return hover(a,b);
      const sorted=(a,b)=>[Math.min(a,b),Math.max(a,b)];
      const end=clamp(a,left,width-22);
      if(Math.abs(end-start[0])<6)return;
      zoom={x:sorted(unX(start[0]),unX(end)),y:line?undefined:sorted(unY(start[1]),unY(b))};
      render();
    };
    viewport.onscroll=render;
    const observer=new ResizeObserver(()=>{if(!host.clientWidth || width!==viewport.clientWidth)render();});
    observer.observe(host);
    host.disposeChart=()=>{observer.disconnect();chart.dispose();};
    render();
  }
