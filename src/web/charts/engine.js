import {button,bar} from '../controls.js';

export const clamp=(v,a,b)=>Math.max(a,Math.min(b,v));
export const numeric=range=>({type:'value',scale:true,boundaryGap:['4%','4%'],min:range?.[0],max:range?.[1]});
export const style=(s,v)=>({color:s.color,opacity:v.opacity(s)});

// Compute bounds from the complete active series, independent of the visible window.
export function valueAxis(groups,zero=true){
  let min=zero?0:Infinity,max=zero?0:-Infinity;
  for(const group of groups)for(const value of group.values){
    if(value==null)continue;
    min=Math.min(min,Array.isArray(value)?value[0]:value);
    max=Math.max(max,Array.isArray(value)?value[4]:value);
  }
  if(!Number.isFinite(min))return numeric();
  const pad=(max-min)*.04 || Math.abs(min)*.04 || 1;
  return numeric([zero && min===0?0:min-pad,zero && max===0 && min<0?0:max+pad]);
}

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

export function mountChart(host,data,plugin,group){
  const palette = ['#007863','#b64a24','#6250ae','#986806','#2273ac','#a33d7b'];
  const series = Object.entries(data.series || {}).map(([name, values], n) =>
    ({name, values, color:palette[(group?.color(name)??n) % palette.length], visible:true}));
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
  const view=node('span','ec-view');
  view.tabIndex=0;
  view.setAttribute('aria-label',host.dataset.title+'，展开查看数据可读取原值');
  const tip = node('output','chart-tip chart-values');
  tip.hidden = true;
  plot.append(view,tip);
  const zoomMode=plugin.zoom || (plugin.columns?.length && (plugin.rows?'xy':'x'));
  let highlighted,zoom,drag,remainder=0;
  const link=group?.link;
  function setRange(range){
    if(link)return link.change(host,range);
    zoom=range;
    remainder=0;
    render();
  }
  plugin.controls?.({head,legend,node,series,render,setRange});
  const horizontal=zoomMode==='x';
  if(zoomMode&&!group){
    const reset=button('↺',()=>{setRange(null);});
    reset.title=plugin.resetTitle||'还原缩放';
    reset.setAttribute('aria-label',reset.title);
    reset.className='chart-action';
    head.append(node('small','','拖动框选缩放'),reset);
  }
  if(!group){
    const download = node('a','chart-action','↓');
    download.download = host.dataset.path.split('/').pop();
    download.href = host.dataset.src;
    download.title = '下载原始数据';
    download.setAttribute('aria-label',download.title);
    head.append(download);
  }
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

  const active=()=>series.filter(s=>s.visible);
  if(!plugin.radial)for (const s of series) {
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
  const inside=(a,b)=>plugin.radial || a>=left-.1 && a<=width-22+.1 && b>=top-.1 && b<=bottom+.1;
  const selection=node('span','chart-selection'),cursor=node('span','chart-cursor');
  selection.hidden=cursor.hidden=true;
  plot.append(selection,cursor);
  function hide(){tip.hidden=cursor.hidden=true;}
  function leave(){hide();link?.cursor();}
  host.setWindow=(x,local)=>{
    zoom=x?{x,y:local?local.y:zoom?.y}:null;
    remainder=0;
    render();
  };
  if(link?.range)zoom={x:link.range};
  host.reset=()=>setRange(null);

  function render(){
    hide();
    if(chart.isDisposed() || !host.isConnected || !plot.clientWidth)return;
    width=plot.clientWidth;
    const span=Math.max(1,width-left-22);
    const first=count && zoom ? zoom.x[0] : 0;
    const start=rowLabels.length && zoom?.y ? zoom.y[0] : 0;
    const columns=labels.slice(first,count && zoom ? zoom.x[1]+1 : count);
    const rows=rowLabels.slice(start,rowLabels.length && zoom?.y ? zoom.y[1]+1 : rowLabels.length);
    const n=columns.length,dx=span/(n||1),dy=(bottom-top)/(rows.length||1);
    view.style.width=width+'px';
    if(chart.getWidth()!==width)chart.resize({width,height});
    const axis={axisLine:{onZero:false},splitLine:{lineStyle:{color:'#e6eeea'}},
      axisLabel:{hideOverlap:true,overflow:'truncate',color:'#49635f'},nameTextStyle:{color:'#396258'}};
    const groups=active();
    current={groups,zoom,span,width,palette,opacity,first,start,columns,rows,dx,dy,px,py,unX,unY,hit,
      top,cursor,node,show,hide,
      layout({series,index}){
        const g=groups.findIndex(s=>s.name===series);
        if(g<0 || index<first || (n && index>=first+n) || groups[g].values[index]==null)return;
        return chart.getModel().getSeriesByIndex(g).getData().getItemLayout(index-first);
      }};
    const {xAxis,yAxis,series:plots,...extra}=plugin.option(current);
    const axes=plugin.radial?{}:{
      grid:{left,right:22,top,bottom:height-bottom,outerBoundsMode:'none'},
      xAxis:{...axis,name:plugin.x,nameLocation:'middle',nameGap:34,...xAxis,
        axisLabel:{...axis.axisLabel,width:n?Math.max(52,dx-3):70}},
      yAxis:{...axis,name:plugin.y,nameGap:10,axisLabel:{...axis.axisLabel,width:left-10},...yAxis},
    };
    chart.setOption({animation:false,tooltip:{show:false},...extra,...axes,
      series:plots.map(s=>({...s,progressive:0,emphasis:{disabled:true}}))
    },{notMerge:true});
    if(link?.stepValue!==undefined)host.pointAt(link.stepValue);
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
    if(a.index===undefined && a.x===undefined)return (head.offsetWidth?head:host).getBoundingClientRect();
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
    if(!e.detail&&link)return linkedHits;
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
    if(!inside(a,b))return leave();
    if(link)return link.cursor(count?current.first+clamp(unX(a),0,current.columns.length-1):link.nearest(unX(a)),host,b);
    if(plugin.hover)return plugin.hover(current,a,b);
    const hits=plugin.hits(current,a,b,false);
    const lines=hits.slice(0,10).map(host.describeHit);
    if(plugin.candidates && hits.length>1)lines.unshift(hits.length+' 个候选点');
    show(lines,a,b);
  }
  chart.getZr().on('mousemove',e=>{if(!drag)hover(e.offsetX,e.offsetY);});
  let linkedHits=[];
  host.pointAt=(x,b)=>{
    hide();
    linkedHits=[];
    if(!current||x===undefined)return;
    const a=px(count?x-current.first:x);
    if(!inside(a,top))return;
    cursor.hidden=false;
    cursor.style.left=a+'px';
    cursor.replaceChildren();
    if(plugin.readAt){
      linkedHits=plugin.readAt(current,x,b??top);
      return;
    }
    const hits=plugin.hits(current,a,b??(top+current.dy/2),false);
    linkedHits=hits.filter(h=>position(h));
    show(hits.slice(0,10).map(host.describeHit),a,b??top);
  };
  view.onkeydown=e=>{
    if(e.key==='Escape')return leave();
    if(link&&['ArrowLeft','ArrowRight'].includes(e.key)){
      e.preventDefault();
      return link.step(e.key==='ArrowRight'?1:-1);
    }
    if(e.key==='Home'){e.preventDefault();setRange(null);return;}
    plugin.keydown?.(current,e);
  };
  view.onblur=leave;
  view.onpointermove=e=>{
    if(!drag)return;
    const [a,b]=coords(e);
    selection.hidden=false;
    Object.assign(selection.style,{left:Math.min(a,drag[0])+'px',top:(horizontal?top:Math.min(b,drag[1]))+'px',
      width:Math.abs(a-drag[0])+'px',height:(horizontal?bottom-top:Math.abs(b-drag[1]))+'px'});
  };
  view.onpointerleave=e=>{if(e.pointerType!=='touch')leave();};
  view.onpointerdown=e=>{
    if(!zoomMode || e.button!==0 || host.closest('.picking') || !inside(...coords(e)))return;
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
    if(count){
      const column=x=>current.first+clamp(unX(x),0,current.columns.length-1);
      const row=y=>current.start+clamp(unY(clamp(y,top,bottom)),0,current.rows.length-1);
      setRange({x:sorted(column(start[0]),column(end)),y:horizontal?undefined:sorted(row(start[1]),row(b))});
    }else setRange({x:sorted(unX(start[0]),unX(end)),y:horizontal?undefined:sorted(unY(start[1]),unY(b))});
  };
  if(count||link)view.addEventListener('wheel',e=>{
    const delta=e.deltaX || (e.shiftKey?e.deltaY:0);
    if(!delta || (!e.shiftKey && Math.abs(e.deltaY)>Math.abs(delta)) || !zoom || (count && current.columns.length===count) || e.ctrlKey)return;
    e.preventDefault();
    if(!count)return link.pan(delta/current.span);
    const {first,columns,dx}=current, last=count-columns.length;
    remainder+=delta*(e.deltaMode===1?16:e.deltaMode===2?width:1)/dx;
    const steps=Math.trunc(remainder);
    const next=clamp(first+steps,0,last);
    remainder-=steps;
    if((next===0 && remainder<0)||(next===last && remainder>0))remainder=0;
    if(next===first)return;
    if(link)return link.change(host,{...zoom,x:[next,next+columns.length-1]});
    zoom.x=[next,next+columns.length-1];
    render();
  },{passive:false});
  const observer=new ResizeObserver(()=>{if(!host.clientWidth || width!==plot.clientWidth)render();});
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
