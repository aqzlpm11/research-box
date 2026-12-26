import {button,bar} from '../controls.js';

export const clamp=(v,a,b)=>Math.max(a,Math.min(b,v));
export const numeric=range=>({type:'value',scale:true,boundaryGap:['4%','4%'],min:range?.[0],max:range?.[1]});
export const style=(s,v)=>({color:s.color,opacity:v.opacity(s)});

export function columnHits(v,a,b,exact,index=v.first+v.unX(a)){
  return v.groups.map(s=>({series:s.name,index})).filter(h=>!exact || v.hit(h,a,b));
}

export function rectangleCenter(rect){
  if(!rect)return;
  return [rect.x+rect.width/2,rect.y+rect.height/2,Math.abs(rect.width)/2,Math.max(4,Math.abs(rect.height)/2)];
}

function observations(series){
  const total=series.reduce((sum,s)=>sum+s.values.length,0);
  return {total, at(index){
    for(const s of series){
      if(index<s.values.length)return {series:s.name,index};
      index-=s.values.length;
    }
  }};
}

export function mountChart(host,data,plugin){
  const palette = ['#007863','#b64a24','#6250ae','#986806','#2273ac','#a33d7b'];
  const series = Object.entries(data.series || {}).map(([name, values], n) =>
    ({name, values, color:palette[n % palette.length], visible:true}));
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
  plugin.controls?.({head,legend,viewport,node,series,render});
  const horizontal=plugin.zoom==='x';
  if(plugin.zoom){
    const reset=button('↺',()=>{zoom=null;render();});
    reset.title=plugin.resetTitle||'还原缩放';
    reset.setAttribute('aria-label',reset.title);
    reset.className='chart-action';
    head.append(node('small','','拖动框选缩放'),reset);
  }
  head.append(download);
  const table = node('details','chart-data');
  table.append(node('summary','','查看数据'));
  host.replaceChildren(head,legend,plot,table);

  const {describe}=plugin;
  host.describeHit=plugin.describeHit || (a=>describe(a).join(' · '));
  const {total,at}=plugin.table || observations(series);
  let offset=0;
  function tablePage() {
    const grid=node('table','compact'), controls=bar();
    const prev=button('上一页',()=>{offset-=20;tablePage();});
    const next=button('下一页',()=>{offset+=20;tablePage();});
    const end=Math.min(total,offset+20);
    prev.disabled=!offset;
    next.disabled=end===total;
    controls.append(prev, (offset+1)+'–'+end+' / '+total,next);
    for(let n=offset;n<end;n++){
      const a=at(n),row=grid.insertRow();
      row.chartAnchor=plugin.tableAnchor ? plugin.tableAnchor(a) :
        (data.series[a.series][a.index]===null ? null : a);
      for (const part of describe(a)) row.insertCell().textContent=part;
    }
    table.replaceChildren(table.firstChild,controls,grid);
  }
  table.ontoggle=()=>{if (table.open) tablePage();};

  let highlighted,zoom,drag;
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
  const chart=echarts.init(view,null,{renderer:'canvas'});
  const height=290, top=30, bottom=height-56, left=plugin.left||58;
  const labels=plugin.columns||[],rowLabels=plugin.rows||[],count=labels.length;
  let width,current;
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

  function render(){
    hide();
    if(chart.isDisposed() || !host.isConnected || !viewport.clientWidth)return;
    width=viewport.clientWidth;
    const span=Math.max(1,width-left-22);
    // Only materialize the visible category window. Anchors retain original indices.
    const n=Math.min(count,Math.max(1,Math.floor(span/Math.max(64,series.length*14))));
    const m=Math.min(rowLabels.length,6);
    const dx=n?span/n:1,dy=m?(bottom-top)/m:1;
    const first=clamp(Math.round(viewport.scrollLeft/dx),0,count-n);
    const start=clamp(Math.round(viewport.scrollTop/dy),0,rowLabels.length-m);
    const columns=labels.slice(first,first+n),rows=rowLabels.slice(start,start+m);
    surface.style.width=(width+Math.ceil((count-n)*dx))+'px';
    surface.style.height=(height+Math.ceil((rowLabels.length-m)*dy))+'px';
    view.style.width=width+'px';
    if(chart.getWidth()!==width)chart.resize({width,height});
    const axis={axisLine:{onZero:false},splitLine:{lineStyle:{color:'#e6eeea'}},
      axisLabel:{hideOverlap:true,overflow:'truncate',color:'#49635f'},nameTextStyle:{color:'#396258'}};
    const groups=active();
    current={groups,zoom,span,opacity,first,start,columns,rows,dx,dy,px,py,unX,unY,hit,
      top,cursor,node,show,hide,
      layout({series,index}){
        const g=groups.findIndex(s=>s.name===series);
        if(g<0 || index<first || index>=first+n || groups[g].values[index]==null)return;
        return chart.getModel().getSeriesByIndex(g).getData().getItemLayout(index-first);
      }};
    const {xAxis,yAxis,series:plots,...extra}=plugin.option(current);
    chart.setOption({animation:false,tooltip:{show:false},...extra,
      grid:{left,right:22,top,bottom:height-bottom,outerBoundsMode:'none'},
      xAxis:{...axis,name:plugin.x,nameLocation:'middle',nameGap:34,...xAxis,
        axisLabel:{...axis.axisLabel,width:n?dx-3:70}},
      yAxis:{...axis,name:plugin.y,nameGap:10,axisLabel:{...axis.axisLabel,width:left-10},...yAxis},
      series:plots.map(s=>({...s,progressive:0,emphasis:{disabled:true}}))
    },{notMerge:true});
    host.dispatchEvent(new Event('chartdraw',{bubbles:true}));
  }

  function position(a){
    if(!current || (a.series!==undefined && !current.groups.some(s=>s.name===a.series)))return;
    const p=plugin.locate(current,a);
    if(p && inside(...p))return p;
  }
  function hit(anchor,a,b){
    const p=position(anchor);
    return p && Math.abs(a-p[0])<=p[2] && Math.abs(b-p[1])<=p[3];
  }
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
  host.hits=e=>{
    const row=e.target.closest('tr');
    if(row?.chartAnchor)return [row.chartAnchor];
    if(!view.contains(e.target))return [];
    if(!e.detail)return plugin.keyboardHits?.(current)||[];
    const [a,b]=coords(e);
    return inside(a,b)?plugin.hits(current,a,b,true):[];
  };
  function show(lines,a,b){
    if(!lines.length)return hide();
    tip.textContent=lines.join('\n');
    tip.hidden=false;
    tip.style.left=clamp(a+12+tip.offsetWidth<=width?a+12:a-12-tip.offsetWidth,0,width-tip.offsetWidth)+'px';
    tip.style.top=clamp(b+10,0,height-tip.offsetHeight)+'px';
  }
  function hover(a,b){
    if(!inside(a,b))return hide();
    if(plugin.hover)return plugin.hover(current,a,b);
    const hits=plugin.hits(current,a,b,false);
    const lines=hits.slice(0,10).map(host.describeHit);
    if(plugin.candidates && hits.length>1)lines.unshift(hits.length+' 个候选点');
    show(lines,a,b);
  }
  chart.getZr().on('mousemove',e=>{if(!drag)hover(e.offsetX,e.offsetY);});
  view.onkeydown=e=>{
    if(e.key==='Escape')return hide();
    if(e.key==='Home'){e.preventDefault();zoom=null;render();return;}
    plugin.keydown?.(current,e);
  };
  view.onblur=hide;
  view.onpointermove=e=>{
    if(!drag)return;
    const [a,b]=coords(e);
    selection.hidden=false;
    Object.assign(selection.style,{left:Math.min(a,drag[0])+'px',top:(horizontal?top:Math.min(b,drag[1]))+'px',
      width:Math.abs(a-drag[0])+'px',height:(horizontal?bottom-top:Math.abs(b-drag[1]))+'px'});
  };
  view.onpointerleave=e=>{if(e.pointerType!=='touch')hide();};
  view.onpointerdown=e=>{
    if(!plugin.zoom || e.button!==0 || document.body.classList.contains('asking') || !inside(...coords(e)))return;
    drag=coords(e);hide();view.setPointerCapture(e.pointerId);
  };
  view.onpointercancel=()=>{drag=null;selection.hidden=true;};
  view.onpointerup=e=>{
    const start=drag;
    view.onpointercancel();
    const [a,b]=coords(e);
    if(!start || Math.abs(a-start[0])<6 || (!horizontal && Math.abs(b-start[1])<6))return hover(a,b);
    const sorted=(a,b)=>[Math.min(a,b),Math.max(a,b)];
    const end=clamp(a,left,width-22);
    if(Math.abs(end-start[0])<6)return;
    zoom={x:sorted(unX(start[0]),unX(end)),y:horizontal?undefined:sorted(unY(start[1]),unY(b))};
    render();
  };
  viewport.onscroll=render;
  const observer=new ResizeObserver(()=>{if(!host.clientWidth || width!==viewport.clientWidth)render();});
  observer.observe(host);
  host.disposeChart=()=>{
    observer.disconnect();
    chart.dispose();
    delete host.hits;
    delete host.locate;
    delete host.describeHit;
    delete host.disposeChart;
  };
  render();
}
