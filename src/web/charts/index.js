let engine;
function loadEngine() {
  if (!engine) engine = new Promise((resolve,reject)=>{
    const script = document.createElement('script');
    script.src = '/echarts.min.js';
    script.onload = () => window.echarts?.version === '6.0.0' ? resolve() : reject();
    script.onerror = () => {engine=null;reject();};
    document.head.append(script);
  });
  return engine;
}

// Closed reports do not fetch plugin data.
const near=new IntersectionObserver(entries=>{
  for(const entry of entries)if(entry.isIntersecting&&entry.target.isConnected){
    near.unobserve(entry.target);
    loadChart.observe(entry.target);
  }
},{rootMargin:'300px'});
const loadChart = new ResizeObserver(entries => {
  for (const entry of entries) {
    const host = entry.target;
    if (!host.isConnected) {loadChart.unobserve(host);continue;}
    if (!host.getClientRects().length || !entry.contentRect.width) continue;
    loadChart.unobserve(host);
    host.dataset.loaded = '1';
    const {plugin,src}=host.dataset;
    if (!Object.hasOwn(rbReader.plugins,plugin)) {
      host.textContent = host.dataset.title + ' · 缺少可视化插件 ' + host.dataset.plugin;
      continue;
    }
    const abort=new AbortController();
    host.disposeChart=()=>abort.abort();
    const current=()=>!abort.signal.aborted && host.isConnected &&
      host.dataset.src===src && host.dataset.plugin===plugin;
    function unavailable(){
        if(!current())return;
        host.disposeChart?.();
        const link=document.createElement('a');
        link.href=src;
        link.download=host.dataset.path.split('/').pop();
        link.textContent=plugin==='html'?'下载源码':'下载原始数据';
        host.replaceChildren(host.dataset.title+(window.echarts||plugin==='html' ? ' · 图表不可用 ' : ' · ECharts 加载失败 '),link);
    }
    if(plugin==='html'){
      import('./html.js').then(({mountHTML})=>{if(current())mountHTML(host);}).catch(unavailable);
      continue;
    }
    const file=fetch(host.dataset.src,{signal:abort.signal}).then(response=>{
      if (!response.ok) throw Error();
      return response.json();
    });
    Promise.all([loadEngine(), file, import("./"+plugin+".js"), import("./engine.js")])
      .then(([,data,module,{mountChart}])=>{
        if(!current())return;
        if(module.mountGroup)return module.mountGroup(host,data,mountChart,current);
        mountChart(host,data,module.create(data));
      }).catch(unavailable);
  }
});
document.addEventListener('toggle',event=>{
  if(event.target.matches('details:not([open]),dialog:not([open])'))
    for(const host of event.target.querySelectorAll('.chart[data-plugin="html"]'))host.stopHTML?.();
},true);
new MutationObserver(records=>{
  function visit(nodes, handle) {
    for (const node of nodes) {
      if (node.nodeType !== 1) continue;
      if (node.matches('.chart')) handle(node);
      node.querySelectorAll('.chart').forEach(handle);
    }
  }
  for (const record of records) {
    visit(record.removedNodes, host=>{
      if (host.isConnected) return;
      near.unobserve(host);
      loadChart.unobserve(host);
      host.disposeChart?.();
      delete host.dataset.loaded;
    });
    visit(record.addedNodes, host=>{
      if (host.isConnected && !host.dataset.loaded) (host.dataset.plugin==='chart'?near:loadChart).observe(host);
    });
  }
}).observe(document.body,{childList:true,subtree:true});
