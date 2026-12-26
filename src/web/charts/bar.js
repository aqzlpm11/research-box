import {columnHits,rectangleCenter,style} from './engine.js';

export function create(data){
  const {categories,series,x='类别',y='值'}=data;
  return {
    x,y,columns:categories,hits:columnHits,
    describe({series:name,index:i}){
      return [name,x+' '+categories[i],y+' '+(series[name][i]??'缺失')];
    },
    option(v){
      return {xAxis:{type:'category',data:v.columns},yAxis:{type:'value'},
        series:v.groups.map(s=>({type:'bar',name:s.name,itemStyle:style(s,v),barMinHeight:1,
          data:s.values.slice(v.first,v.first+v.columns.length)}))};
    },
    locate(v,a){
      return rectangleCenter(v.layout(a));
    }
  };
}
