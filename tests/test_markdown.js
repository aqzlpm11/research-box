// Run with node --test tests/test_markdown.js. Use the same lexer and renderer as the offline page.
const {test} = require('node:test');
const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const {runInNewContext} = require('node:vm');
const marked = require('../src/web/vendor/marked.umd.js');
const renderer = readFileSync(require.resolve('../src/web/markdown.js'), 'utf8');
const render = runInNewContext(renderer + '\nrenderMarkdown', {
  marked, ids: /@[EAR]\d+/g, links: {},
  esc: text => text.replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;'),
});

async function replacements(before,after){
  const {textEdits}=await import('../src/web/reading.js');
  const changes=textEdits(before,after);
  assert.ok(changes);
  let restored=after;
  for(const {start,end,old} of [...changes].reverse()){
    restored=restored.slice(0,start)+old+restored.slice(end);
  }
  assert.equal(restored,before);
  return changes.map(({start,end,old})=>[old,after.slice(start,end)]);
}

test('reading highlights only the changed values, words, and graphemes',async()=>{
  assert.deepEqual(await replacements(
    'WER 由 12.3% 降到 10.8%，此前仅抽查，结论为失败。👩‍🔬',
    'WER 由 12.3% 降到 10.2%，此前抽查，结论为成功。👨‍🔬'
  ),[['10.8%','10.2%'],['仅',''],['失败','成功'],['👩‍🔬','👨‍🔬']]);
  assert.deepEqual(await replacements('abc','a新bc'),[['','新']]);
  assert.deepEqual(await replacements('未变','未变'),[]);
  assert.deepEqual(await replacements('删除',''),[['删除','']]);
});

test('two distant edits leave a long repeated middle untouched',async()=>{
  const middle='相同的实验设置。'.repeat(1500);
  assert.deepEqual(await replacements('旧'+middle+'10%', '新加'+middle+'15%'),
    [['旧','新加'],['10%','15%']]);
});

test('numbers keep units and nearby punctuation outside the change',async()=>{
  assert.deepEqual(await replacements('准确率 10.8%，对照 12.3%。', '准确率 10.2%，对照 12.3%。'),
    [['10.8%','10.2%']]);
  assert.deepEqual(await replacements('误差 1.2e-3‰、3.4e-3‰', '误差 1.3e-3‰、3.4e-3‰'),
    [['1.2e-3‰','1.3e-3‰']]);
});

test('combining marks stay with their base grapheme',async()=>{
  assert.deepEqual(await replacements('cafe\u0301 100%', 'cafe\u0300 100%'), [['e\u0301','e\u0300']]);
});

test('digit keycaps stay whole like other emoji graphemes',async()=>{
  assert.deepEqual(await replacements('A 1️⃣ B', 'A 2️⃣ B'), [['1️⃣','2️⃣']]);
});

test('repeated values stay inside newline-separated cells or code lines',async()=>{
  assert.deepEqual(await replacements('指标\n10.8%\n10.8%\n10.8%', '指标\n10.8%\n10.2%\n10.8%'),
    [['10.8%','10.2%']]);
  assert.deepEqual(await replacements('12.3%\n12.3%', '12.3%\n10.2%'), [['12.3%','10.2%']]);
});

test('several edits within long repeated text stay localized',async()=>{
  const middle='相同的实验设置。'.repeat(800);
  assert.deepEqual(await replacements('甲'+middle+'乙'+middle+'丙', '子'+middle+'丑'+middle+'寅'),
    [['甲','子'],['乙','丑'],['丙','寅']]);
});

test('table headers and values preserve explicit alignment and otherwise use the centered default', () => {
  const html=render('|A|B|C|D|\n|---|:---|:---:|---:|\n|1|2|3|4|');
  assert.ok(html.includes('<th>A</th><th class="align-left">B</th><th>C</th><th class="align-right">D</th>'));
  assert.ok(html.includes('<td>1</td><td class="align-left">2</td><td>3</td><td class="align-right">4</td>'));
});

test('one-line disclosure closes before following text', () => {
  const html = render('<details><summary>xxx</summary> xxx</details>\nafter');
  assert.match(html, /^<details><summary>xxx<\/summary><p>\s*xxx<\/p><\/details><p>after<\/p>$/);
});

test('expanded, nested disclosures keep Markdown structure and code examples', () => {
  const html = render([
    '<details open>', '<summary>**结果**</summary>', '', '- 甲', '- 乙', '',
    '<details><summary>示例</summary>', '~~~html', '</details>', '~~~', '</details>', '</details>'
  ].join('\n'));
  assert.match(html, /^<details open><summary><strong>结果<\/strong><\/summary>/);
  assert.ok(html.includes('<ul><li>甲</li><li>乙</li></ul>'));
  assert.ok(html.includes('<details><summary>示例</summary>'));
  assert.ok(html.endsWith('&lt;/details&gt;</code></pre></details></details>'));
});

test('untrusted HTML, unmatched tags and literal examples stay inert', () => {
  for (const text of [
    '<details onclick="bad()"><summary>标题</summary>正文</details>',
    '<details><summary>标题</summary>正文',
    '~~~html\n<details><summary>标题</summary>正文</details>\n~~~',
    '\x60<details><summary>标题</summary>正文</details>\x60',
  ]) assert.doesNotMatch(render(text), /<\/?(details|summary)\b/);
  const html = render('<details><summary>标题</summary><img src=x onerror="bad()"></details>');
  assert.doesNotMatch(html, /<img\b/);
});

test('bare URLs, angle autolinks and email addresses stay literal', () => {
  const html = render('https://example.invalid/a?x=1&y=2 www.example.invalid <https://example.invalid> a@example.invalid');
  assert.doesNotMatch(html, /<a\b/);
  assert.ok(html.includes('https://example.invalid/a?x=1&amp;y=2'));
  assert.ok(html.includes('www.example.invalid &lt;https://example.invalid&gt; a@example.invalid'));
});

test('only explicit HTTP links are active in Markdown and disclosures', () => {
  const html = render([
    '<details><summary>https://example.invalid</summary>',
    '[**结果**](https://example.invalid/chart) [原文][src] http://example.invalid/plain',
    '</details>', '', '[src]: http://example.invalid/report', '',
    '[危险](javascript:alert(1))', '~~~', '[示例](https://example.invalid)', '~~~',
  ].join('\n'));
  assert.deepEqual([...html.matchAll(/href="([^"]*)"/g)].map(m => m[1]),
    ['https://example.invalid/chart', 'http://example.invalid/report']);
  assert.ok(html.includes('<strong>结果</strong></a>'));
  assert.ok(html.includes('rel="noopener noreferrer"'));
});
