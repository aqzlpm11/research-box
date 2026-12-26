const {test} = require('node:test');
const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const {runInNewContext} = require('node:vm');
const source = readFileSync(require.resolve('../src/web/line.js'), 'utf8');
const chartRenderers = new Map();
const smooth = runInNewContext(source + '\nsmoothLine', {chartRenderers});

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
