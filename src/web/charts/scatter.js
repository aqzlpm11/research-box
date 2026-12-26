import {numeric,style} from './engine.js';

export function create(data){
  const {series,x='X',y='Y'}=data;
  return {
    x,y,zoom:'xy',candidates:true,
    describe({series:name,index:i}){
      const p=series[name][i];
      return [name,p[2]||'#'+(i+1),x+' '+p[0],y+' '+p[1]];
    },
    option(v){
      return {xAxis:numeric(v.zoom?.x),yAxis:numeric(v.zoom?.y),
        series:v.groups.map(s=>({type:'scatter',name:s.name,itemStyle:style(s,v),
          symbolSize:9,data:s.values.map(([a,b])=>[a,b])}))};
    },
    hits(v,a,b){
      const min=v.unX(a-8),max=v.unX(a+8),hits=[];
      for(const s of v.groups)s.values.forEach(([x],index)=>{
        if(x<min || x>max)return;
        const anchor={series:s.name,index};
        if(v.hit(anchor,a,b))hits.push(anchor);
      });
      return hits;
    },
    locate(v,a){
      const [x,y]=series[a.series][a.index];
      return [v.px(x),v.py(y),8,8];
    }
  };
}
