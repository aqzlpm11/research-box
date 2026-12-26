let engine;
function loadEngine() {
  if (!engine) engine = new Promise((resolve,reject)=>{
    const script = document.createElement('script');
    script.src = '/echarts.min.js';
    script.onload = () => window.echarts?.version === '6.0.0' ? resolve() : reject();
    script.onerror = () => reject();
    document.head.append(script);
  });
  return engine;
}

// Closed reports do not fetch plugin data.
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
    const file=fetch(host.dataset.src,{signal:abort.signal}).then(response=>{
      if (!response.ok) throw Error();
      return response.json();
    });
    const current=()=>!abort.signal.aborted && host.isConnected &&
      host.dataset.src===src && host.dataset.plugin===plugin;
    Promise.all([loadEngine(), file, import("./"+plugin+".js"), import("./engine.js")])
      .then(([,data,{create},{mountChart}])=>{
        if(current())mountChart(host,data,create(data));
      }).catch(()=>{
        if(!current())return;
        host.disposeChart?.();
        const link=document.createElement('a');
        link.href=src;
        link.download=host.dataset.path.split('/').pop();
        link.textContent='下载原始数据';
        host.replaceChildren(host.dataset.title+(window.echarts ? ' · 图表不可用 ' : ' · ECharts 加载失败 '),link);
      });
  }
});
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
      loadChart.unobserve(host);
      host.disposeChart?.();
      delete host.dataset.loaded;
    });
    visit(record.addedNodes, host=>{
      if (host.isConnected && !host.dataset.loaded) loadChart.observe(host);
    });
  }
}).observe(document.body,{childList:true,subtree:true});
