import {button} from '../controls.js';

export function create(data){
  const {columns:labels,rows:rowLabels,x='列',y='行',metric='值'}=data;
  const count=labels.length;
  let selectedCell,current;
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
    controls({legend,viewport,node,render}){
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
        const {columns,rows,dx,dy}=current;
        viewport.scrollTo((j-Math.floor(columns.length/2))*dx,(i-Math.floor(rows.length/2))*dy);
        render();
        message.textContent=describe(selectedCell).join(' · ');
      }),message);
    },
    option(v){
      current=v;
      const {first,start,columns,rows,dx}=v;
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
      return {xAxis:{type:'category',data:columns},yAxis:{nameLocation:'start',type:'category',inverse:true,data:rows},
        visualMap:{show:false,min:low,max:high===low?low+1:high,dimension:2,
          inRange:{color:['#e5f5ef','#087361']}},
        series:[{type:'heatmap',data:cells,itemStyle:{borderWidth:1,borderColor:'#fff'}}]};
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
