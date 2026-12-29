export const label='箱线图';
import {columnHits,valueAxis,style} from './engine.js';

const five=['下须','Q1','中位数','Q3','上须'];
export function create(data){
  const {categories,series,x='类别',y='值'}=data;
  return {
    x,y,columns:categories,
    describe({series:name,index:i}){
      const values=series[name][i];
      return [name,x+' '+categories[i],y+' '+(values?values.map((n,k)=>five[k]+' '+n).join(' / '):'缺失')];
    },
    option(v){
      return {xAxis:{type:'category',data:v.columns},yAxis:valueAxis(v.groups,false),
        series:v.groups.map(s=>({type:'boxplot',name:s.name,boxWidth:[0,Math.min(48,v.dx*.75/v.groups.length)],
          itemStyle:{...style(s,v),borderColor:s.color,color:s.color+'40',borderWidth:Math.min(2,v.dx*.15/v.groups.length)},
          data:s.values.slice(v.first,v.first+v.columns.length).map(p=>p??Array(5).fill('-'))}))};
    },
    hits(v,a,b,exact){
      return columnHits(v,a,b,exact).filter(h=>{
        if(!exact)return true;
        const values=series[h.series][h.index];
        return b>=v.py(values[4])-4 && b<=v.py(values[0])+4;
      });
    },
    locate(v,a){
      const rect=v.layout(a);
      if(!rect)return;
      const values=series[a.series][a.index];
      const xs=rect.ends.map(p=>p[0]),min=Math.min(...xs),max=Math.max(...xs);
      return [(min+max)/2,v.py(values[2]),(max-min)/2,Math.max(6,Math.abs(v.py(values[4])-v.py(values[0])))];
    }
  };
}
