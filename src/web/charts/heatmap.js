export const label='热力图';
import {button} from '../controls.js';

export function create(data){
  const {columns:labels,rows:rowLabels,x='列',y='行',metric='值'}=data;
  const count=labels.length;
  let selectedCell,clearMessage;
  let low=Infinity, high=-Infinity;
  for(const row of data.values)for(const v of row)if(v!==null){
    low=Math.min(low,v); high=Math.max(high,v);
  }
  function describe({index:i,column:j}){
    return [y+' '+rowLabels[i],x+' '+labels[j],metric+' '+(data.values[i][j]??'缺失')];
  }
  return {
    x,y,describe,left:82,columns:labels,rows:rowLabels,
    table:{total:rowLabels.length*count,at:n=>({index:Math.floor(n/count),column:n%count})},
    tableAnchor:a=>data.values[a.index][a.column]===null?null:a,
    controls({legend,node,setRange}){
      legend.append(node('span','',metric+'  '+low),node('span','heat-scale'),node('span','',high+' · 灰色为缺失'));
      const find=(name,options)=>{
        const field=node('input');
        field.type='search';field.placeholder=name;field.setAttribute('aria-label',name);
        legend.append(field);
        return ()=>options.indexOf(field.value.trim());
      };
      const row=find('查找行',data.rows), column=find('查找列',labels);
      const message=node('small');
      clearMessage=()=>{message.textContent='';};
      legend.append(button('定位',()=>{
        const i=row(),j=column();
        if (i<0 || j<0) {message.textContent='请输入完整行名和列名';return;}
        selectedCell={index:i,column:j};
        const around=(index,total,slots)=>{
          const size=Math.min(total,Math.max(1,Math.floor(slots)));
          const first=Math.max(0,Math.min(total-size,index-Math.floor(size/2)));
          return [first,first+size-1];
        };
        setRange({x:around(j,count,(legend.clientWidth-104)/52),y:around(i,rowLabels.length,8)});
        message.textContent=describe(selectedCell).join(' · ');
      }),message);
    },
    option(v){
      if(!v.zoom){selectedCell=null;clearMessage();}
      const {first,start,columns,rows,dx}=v;
      const cells=[], readable=dx>=30 && v.dy>=18;
      rows.forEach((_,i)=>columns.forEach((_,j)=>{
        const v=data.values[start+i][first+j];
        // ECharts omits NaN cells. Give missing tiles a fixed fill outside the visual map.
        const item={value:[j,i,v??low],visualMap:v!==null};
        if(readable)item.label={show:true,formatter:()=>String(v??'缺失'),
          color:v!==null && v>(low+high)/2?'white':'#244943',width:dx-4,overflow:'truncate'};
        if(v===null)item.itemStyle={color:'#e5e7e8'};
        if(selectedCell?.index===start+i && selectedCell.column===first+j)
          item.itemStyle={...item.itemStyle,borderColor:'#cf7822',borderWidth:2};
        cells.push(item);
      }));
      return {xAxis:{type:'category',data:columns},yAxis:{nameLocation:'start',type:'category',inverse:true,data:rows},
        visualMap:{show:false,min:low,max:high===low?low+1:high,dimension:2,
          inRange:{color:['#e5f5ef','#087361']}},
        series:[{type:'heatmap',data:cells,itemStyle:{borderWidth:readable?1:0,borderColor:'#fff'}}]};
    },
    hits(v,a,b,exact){
      const index=v.start+v.unY(b),column=v.first+v.unX(a);
      return exact && data.values[index]?.[column]==null ? [] : [{index,column}];
    },
    locate({start,first,rows,columns,dx,dy,px,py},{index,column}){
      if(index<start || column<first || index>=start+rows.length || column>=first+columns.length)return;
      return [px(column-first),py(index-start),dx/2,dy/2];
    }
  };
}
