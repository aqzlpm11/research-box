const {test} = require('node:test');
const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const {runInNewContext} = require('node:vm');
const source = readFileSync(require.resolve('../src/web/line.js'), 'utf8');
const chartRenderers = new Map();
const smooth = runInNewContext(source + '\nsmoothLine', {chartRenderers});

test('line axes fit the observations and dense curves retain every sample without dots', () => {
  const {lineRange,lineSeries}=runInNewContext(source+'\n({lineRange,lineSeries})',{chartRenderers});
  const values=Array.from({length:501},(_,i)=>[i,Math.sin(i)]);
  const groups=[{values,name:'A'}], state={weight:0};
  const range=lineRange(groups);
  assert.deepEqual([...range],[0,500]);
  const [curve]=lineSeries(groups,state,range,()=>1,700);
  assert.equal(curve.showSymbol,false);
  assert.equal(curve.data,values);
  assert.equal(state.steps.length,501);
  const zoom=lineRange(groups,{x:[40,60]});
  assert.equal(lineSeries(groups,state,zoom,()=>1,700)[0].symbolSize,3);
  assert.equal(lineSeries(groups,state,zoom,()=>1,700)[0].showSymbol,true);
  assert.equal(lineSeries(groups,state,zoom,()=>1,200)[0].showSymbol,false);
  assert.deepEqual([...lineRange([{values:[[25,1]]}])],[24,26]);
});

test('line plugin retains raw samples and adjusts initial bias', () => {
  assert.equal(typeof chartRenderers.get('line'), 'function');
  const raw = [[0,2],[5,5],[18,1]];
  assert.equal(smooth(raw,0), raw);
  const trend = smooth(raw,.5);
  assert.equal(trend[0][1], 2);
  assert.equal(trend[1][1], 4);
  assert.equal(trend[2][1], 16/7);
  assert.deepEqual(raw, [[0,2],[5,5],[18,1]]);
});

test('missing samples break the trend, including at high smoothing', () => {
  const result = smooth([[0,100],[1,null],[2,-4],[3,-4]],.99);
  assert.equal(result[1][1], null);
  assert.equal(result[2][1], -4);
  assert.equal(result[3][1], -4);
});

test('shared chart code and bundled registration scripts load alongside line', () => {
  const names = ['bar','scatter','heatmap','histogram','boxplot'];
  const modules = ['charts',...names].map(name =>
    readFileSync(require.resolve('../src/web/'+name+'.js'), 'utf8'));
  const registry = new Map();
  runInNewContext([source,...modules].join('\n'), {chartRenderers:registry});
  assert.deepEqual([...registry.keys()], ['line',...names]);
  for (const draw of registry.values()) assert.equal(typeof draw, 'function');
});
