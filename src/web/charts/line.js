export const label='折线图';
import {clamp,numeric} from './engine.js';
// Bias-corrected EMA. Reset across explicit gaps and compute before zooming.
function smoothLine(points, weight) {
  if (!weight) return points;
  let sum = 0, mass = 0;
  return points.map(([x,y]) => {
    if (y === null) {
      sum = mass = 0;
      return [x,null];
    }
    sum = weight * sum + (1-weight) * y;
    mass = weight * mass + (1-weight);
    return [x,sum / mass];
  });
}

function lowerBound(points, x) {
  let lo = 0, hi = points.length;
  while (lo < hi) {
    const mid = (lo + hi) >>> 1;
    if (points[mid][0] < x) lo = mid + 1;
    else hi = mid;
  }
  return lo;
}


function lineControls(head,series,initial,render) {
  const state={weight:initial, steps:[], index:-1};
  const controls=document.createElement('span');
  controls.className='chart-controls';
  const slider=document.createElement('input');
  const number=document.createElement('input');
  slider.type='range';
  number.type='number';
  for (const input of [slider,number]) {
    input.setAttribute('aria-label',input===slider?'平滑':'平滑系数');
    input.min='0';input.max='0.99';input.step='0.01';
    input.value=initial;
  }
  function adjust(value) {
    state.weight=Math.max(0,Math.min(.99,value));
    slider.value=number.value=state.weight;
    for (const s of series) s.trend=smoothLine(s.values,state.weight);
    render();
  }
  slider.oninput=()=>adjust(slider.valueAsNumber);
  number.onchange=()=>adjust(Number.isFinite(number.valueAsNumber)?number.valueAsNumber:state.weight);
  number.onkeydown=e=>{
    if(e.key==='Enter'){e.preventDefault();number.blur();}
  };
  controls.append('平滑',slider,number);
  controls.title='指数移动平均，系数越大越平滑。0 显示原始数据。';
  head.append(controls);
  for (const s of series) s.trend=smoothLine(s.values,initial);
  return state;
}

function lineRange(groups,zoom) {
  if(zoom)return zoom.x;
  if(!groups.length)return [0,1];
  const min=Math.min(...groups.map(s=>s.values[0][0]));
  const max=Math.max(...groups.map(s=>s.values.at(-1)[0]));
  return min===max ? [min-1,max+1] : [min,max];
}

function lineSeries(groups,state,range,opacity,width) {
  const steps=new Set(), output=[];
  for (const s of groups) {
    let visible=0;
    for (const [x,y] of s.values) {
      if(y!==null && x>=range[0] && x<=range[1]){
        steps.add(x);
        visible++;
      }
    }
    const dense=visible*14>width || s.values.length>1500;
    function curve(points,raw) {
      const alpha=opacity(s)*(raw ? .3 : 1);
      output.push({type:'line',name:s.name,data:points,connectNulls:false,smooth:false,
        showSymbol:!dense,symbol:'circle',symbolSize:3,clip:true,
        lineStyle:{width:raw?1:dense?1.5:2,color:s.color,opacity:alpha},
        itemStyle:{color:s.color,opacity:alpha}});
      if (dense) {
        const alone=points.filter((p,i)=>p[1]!==null && points[i-1]?.[1]==null && points[i+1]?.[1]==null);
        if(alone.length)output.push({type:'scatter',name:s.name,data:alone,
          symbolSize:3,itemStyle:{color:s.color,opacity:alpha}});
      }
    }
    curve(s.values,!!state.weight);
    if(state.weight)curve(s.trend,false);
  }
  state.steps=[...steps].sort((a,b)=>a-b);
  state.index=-1;
  return output;
}

function nearestStep(steps,x) {
  let lo=0,hi=steps.length-1;
  while(lo<hi){
    const mid=(lo+hi)>>>1;
    if(steps[mid]<x)lo=mid+1;else hi=mid;
  }
  return lo && x-steps[lo-1]<steps[lo]-x?lo-1:lo;
}

function lineValues(groups,state,axis,metric,x=state.steps[state.index],linked=false) {
  if(x===undefined)return [];
  return groups.map(s=>{
    const index=lowerBound(s.values,x);
    const p=s.values[index];
    const value=p && p[0]===x ? p[1] : null;
    const trend=value===null ? null : s.trend[index][1];
    return {anchor:value===null ? null : {series:s.name,axis,metric,x,value},
      text:s.name+' · '+(value??(!linked?'—':p&&p[0]===x?'缺失':'未采样'))+(state.weight?' · '+(trend===null?'—':Number(trend.toPrecision(9))):'')};
  });
}

export {smoothLine, lineRange, lineSeries};

export function create(data){
  const {x='step',y='值'}=data;
  let state;
  function readLine({groups,px,py,top,cursor,node,show,hide},b,step=state.steps[state.index],linked=false){
    if(step===undefined)return hide();
    const a=px(step);
    cursor.hidden=false;
    cursor.style.left=a+'px';
    const values=lineValues(groups,state,x,y,step,linked);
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
    return values.map(r=>r.anchor).filter(Boolean);
  }
  const values=v=>lineValues(v.groups,state,x,y);
  const keyboardHits=v=>values(v).map(r=>r.anchor).filter(Boolean);
  return {
    readAt:(v,step,b)=>readLine(v,b,step,true),
    indexed:a=>({series:a.series,index:lowerBound(data.series[a.series],a.x)}),
    x,y,zoom:'x',resetTitle:'还原全程',keyboardHits,
    controls({head,series,render}){
      state=lineControls(head,series,data.smooth||0,render);
    },
    tableAnchor({series,index}){
      const [step,value]=data.series[series][index];
      return value===null ? null : {series,axis:x,metric:y,x:step,value};
    },
    describe({series,index}){
      const [step,value]=data.series[series][index];
      return [series,x+' '+step,y+' '+(value??'缺失')];
    },
    describeHit:a=>a.series+' · '+(a.value??data.series[a.series][a.index][1]),
    option(v){
      const range=lineRange(v.groups,v.zoom);
      return {xAxis:numeric(range),yAxis:numeric(),
        series:lineSeries(v.groups,state,range,v.opacity,v.span)};
    },
    hits(v,a,b){
      state.index=nearestStep(state.steps,v.unX(a));
      return keyboardHits(v).filter(h=>v.hit(h,a,b));
    },
    locate(v,a){
      const [step,value]=a.index===undefined?[a.x,a.value]:data.series[a.series][a.index];
      return [v.px(step),v.py(value),10,10];
    },
    hover(v,a,b){
      state.index=nearestStep(state.steps,v.unX(a));
      readLine(v,b);
    },
    keydown(v,e){
      if(!['ArrowLeft','ArrowRight'].includes(e.key))return;
      e.preventDefault();
      state.index=clamp(state.index+(e.key==='ArrowLeft'?-1:1),0,state.steps.length-1);
      readLine(v,v.top);
    }
  };
}
