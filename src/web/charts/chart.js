import {button} from '../controls.js';
import {clamp} from './engine.js';

// Only the coordinator broadcasts. Rendering a peer never publishes another change.
function shared(plots,hosts){
  const labels=plots[0].plugin.columns;
  const values=new Set();
  if(!labels)for(const {data} of plots)for(const points of Object.values(data.series))
    for(const [x] of points)values.add(x);
  const steps=labels?labels.map((_,i)=>i):[...values].sort((a,b)=>a-b);
  const bounds=steps.length===1&&!labels?[steps[0]-1,steps[0]+1]:[steps[0],steps.at(-1)];
  const initial=labels?null:bounds;
  let frame,step;
  const link={
    range:initial,
    get stepValue(){return step;},
    change(source,range){
      link.range=range?.x||initial;
      link.cursor();
      for(const el of hosts)el.setWindow?.(link.range,!range?{}:el===source?range:null);
    },
    pan(fraction){
      const [a,b]=link.range;
      const move=clamp((b-a)*fraction,bounds[0]-a,bounds[1]-b);
      if(move)link.change(null,{x:[a+move,b+move]});
    },
    index(x){
      let lo=0,hi=steps.length-1;
      while(lo<hi){
        const mid=(lo+hi)>>>1;
        if(steps[mid]<x)lo=mid+1;else hi=mid;
      }
      return lo;
    },
    nearest(x){
      const i=link.index(x);
      const [a,b]=link.range||bounds;
      const left=steps[i-1],right=steps[i];
      const closest=left>=a&&(right>b||x-left<right-x)?left:right;
      if(closest>=a&&closest<=b)return closest;
    },
    step(direction){
      const [a,b]=link.range||bounds;
      const next=steps[step===undefined?link.index(a):link.index(step)+direction];
      if(next>=a&&next<=b)link.cursor(next);
    },
    cursor(x,source,y){
      step=x;
      cancelAnimationFrame(frame);
      frame=requestAnimationFrame(()=>{
        for(const el of hosts)el.pointAt?.(x,el===source?y:undefined);
      });
    },
    dispose(){cancelAnimationFrame(frame);}
  };
  return link;
}

export async function mountGroup(host,data,mount,current){
  const many=data.plots.length>1,linked=many&&data.sharex;
  const plots=await Promise.all(data.plots.map(async({type,title,...values},i)=>{
    if(!Object.hasOwn(rbReader.plugins,type)||type==='chart'||type==='html')throw Error();
    const mod=await import('./'+type+'.js');
    return {plugin:mod.create(values,linked),data:values,title:title||(many?'子图 '+(i+1)+' · '+mod.label:'')};
  }));
  if(!current())return;
  const grid=document.createElement('span'),head=document.createElement('span');
  grid.className='plot-grid';
  head.className='chart-head';
  const name=document.createElement('strong');
  name.textContent=host.dataset.title;
  const download=document.createElement('a');
  download.href=host.dataset.src;
  download.download=host.dataset.path.split('/').pop();
  download.textContent='下载原始数据';
  const hosts=plots.map(({title},i)=>{
    const el=document.createElement('span');
    el.dataset.plot=i;
    el.dataset.title=title;
    grid.append(el);
    return el;
  });
  const colors=new Map();
  const group={color(key){
    if(!colors.has(key))colors.set(key,colors.size);
    return colors.get(key);
  },link:linked?shared(plots,hosts):null};
  const reset=button('还原缩放',()=>{
    if(linked)group.link.change(null,null);
    else for(const el of hosts)el.reset?.();
  });
  const full=button('全屏',()=>{
    if(host.matches(':popover-open'))host.hidePopover();
    else{host.popover='auto';host.showPopover();full.textContent='退出全屏';}
  });
  host.onbeforetoggle=e=>{
    if(e.newState==='closed'){
      full.textContent='全屏';
      setTimeout(()=>{if(!host.matches(':popover-open'))host.removeAttribute('popover');},0);
    }
  };
  head.append(name,reset,full,download);
  host.replaceChildren(head,grid);
  const layout=new ResizeObserver(()=>{
    const n=Math.min(plots.length,data.columns??2,Math.max(1,Math.floor((grid.clientWidth+12)/365)));
    grid.style.gridTemplateColumns='repeat('+n+', minmax(0,1fr))';
  });
  layout.observe(grid);
  const lazy=new IntersectionObserver(entries=>{
    for(const {target:el,isIntersecting} of entries){
      if(!current()||!isIntersecting||!el.clientWidth)continue;
      lazy.unobserve(el);
      const {data,plugin}=plots[el.dataset.plot];
      mount(el,data,plugin,group);
      if(!many){
        const controls=el.querySelector('.chart-head');
        if(!el.dataset.title||el.dataset.title===host.dataset.title)controls.firstChild.remove();
        head.insertBefore(controls,reset);
      }
    }
  },{rootMargin:'250px'});
  hosts.forEach(el=>lazy.observe(el));
  host.hits=e=>{
    const el=e.target.closest('[data-plot]');
    if(!el)return [];
    const plot=Number(el.dataset.plot);
    const hits=el.hits?.(e)||[];
    const {indexed}=plots[plot].plugin;
    return hits.length?hits.map(a=>({plot,...(indexed?indexed(a):a)})):[{plot}];
  };
  host.locate=a=>a.plot===undefined?head.getBoundingClientRect():hosts[a.plot]?.locate?.(a);
  host.describeHit=a=>{
    const text=a.index===undefined?'':hosts[a.plot].describeHit(a);
    const prefix='子图 '+(a.plot+1)+' · ';
    const title=plots[a.plot].title;
    return (title.startsWith(prefix)?title:prefix+title)+' '+text;
  };
  host.disposeChart=()=>{
    lazy.disconnect();
    layout.disconnect();
    group.link?.dispose();
    hosts.forEach(el=>el.disposeChart?.());
    delete host.locate;
    delete host.hits;
    delete host.describeHit;
    host.onbeforetoggle=null;
  };
}
