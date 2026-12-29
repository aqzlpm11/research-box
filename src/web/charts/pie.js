export const label='饼图';
export function create({categories,series,x,y}){
  const [name,values]=Object.entries(series)[0];
  const total=values.reduce((a,b)=>a+b,0);
  const percent=i=>Number((values[i]/total*100).toFixed(2))+'%';
  const anchor=index=>({series:name,index});
  return {
    radial:true,
    describe({index:i}){
      return [(x?x+' ':'')+categories[i],name+' '+values[i]+(y?' '+y:''),percent(i)];
    },
    option(v){
      return {color:v.palette,series:[{type:'pie',name,radius:'72%',minAngle:0,
        label:{show:v.width>=470,formatter:({dataIndex:i})=>categories[i]+' '+percent(i),
          width:Math.max(55,(v.width-290)/2),overflow:'truncate'},
        labelLayout:{hideOverlap:true},avoidLabelOverlap:true,
        data:values.map((value,i)=>({value,name:categories[i],label:value?undefined:{show:false}}))
      }]};
    },
    hits(v,x,y){
      for(let i=0;i<values.length;i++){
        if(!values[i])continue;
        const a=anchor(i),p=v.layout(a);
        if(!p)continue;
        const dx=x-p.cx,dy=y-p.cy,r=Math.hypot(dx,dy);
        if(!r || r>p.r || r<p.r0)return [];
        const turn=2*Math.PI;
        const angle=((Math.atan2(dy,dx)-p.startAngle)%turn+turn)%turn;
        if(angle<p.endAngle-p.startAngle)return [a];
      }
      return [];
    },
    locate(v,a){
      if(!values[a.index])return;
      const p=v.layout(a);
      if(!p)return;
      const angle=(p.startAngle+p.endAngle)/2;
      return [p.cx+p.r*.65*Math.cos(angle),p.cy+p.r*.65*Math.sin(angle)];
    }
  };
}
