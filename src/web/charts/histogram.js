export const label='直方图';
import {clamp,columnHits,rectangleCenter,numeric,style,valueAxis} from './engine.js';

export function create(data,linked=false){
  const {edges,series,x='区间',y='计数'}=data;
  const count=edges.length-1, stepped=Object.keys(series).length>1;
  const interval=i=>'['+edges[i]+', '+edges[i+1]+(i===count-1?']':')');
  function locate(v,a){
    const i=a.index;
    if(stepped&&linked)return [v.px(i-v.first),v.py(series[a.series][i]),v.dx/2,9];
    if(stepped){
      const left=v.px(edges[i]),right=v.px(edges[i+1]);
      return [(left+right)/2,v.py(series[a.series][i]),(right-left)/2,9];
    }
    return rectangleCenter(v.layout(a));
  }
  return {
    x,y,locate,columns:stepped&&!linked?[]:Array.from({length:count},(_,i)=>interval(i)),
    describe({series:name,index:i}){
      return [name,x+' '+interval(i),y+' '+series[name][i]];
    },
    option(v){
      return {xAxis:stepped&&!linked?numeric():{type:'category',data:v.columns},yAxis:stepped?{type:'value'}:valueAxis(v.groups),
        series:v.groups.map(s=>{
          const base={name:s.name,itemStyle:style(s,v)};
          if(stepped&&linked)return {...base,type:'line',step:'middle',showSymbol:false,lineStyle:base.itemStyle,
            data:s.values.slice(v.first,v.first+v.columns.length)};
          if(stepped)return {...base,type:'line',step:'end',showSymbol:false,lineStyle:base.itemStyle,
            data:edges.map((edge,i)=>[edge,s.values[Math.min(i,count-1)]])};
          return {...base,type:'bar',barMinWidth:0,barWidth:'100%',
            data:s.values.slice(v.first,v.first+v.columns.length)};
        })};
    },
    hits(v,a,b,exact){
      if(!stepped||linked)return columnHits(v,a,b,exact);
      const value=v.unX(a);
      if(value<edges[0] || value>edges[count])return [];
      const i=clamp(Math.floor((value-edges[0])/(edges[1]-edges[0])),0,count-1);
      const hits=columnHits(v,a,b,exact,i);
      if(hits.length<2)return hits;
      const distance=h=>Math.abs(locate(v,h)[1]-b);
      const nearest=Math.min(...hits.map(distance));
      return hits.filter(h=>distance(h)<=nearest+1);
    }
  };
}
