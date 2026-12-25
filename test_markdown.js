// Run with node --test test_markdown.js. Use the same lexer and renderer as the offline page.
const {test} = require('node:test');
const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const {runInNewContext} = require('node:vm');
const marked = require('./templates/vendor/marked.umd.js');
const page = readFileSync(require.resolve('./templates/reader.html'), 'utf8');
const renderer = page.slice(page.indexOf('const disclosureHead='), page.indexOf('function rich('));
const render = runInNewContext(renderer + '\nrenderMarkdown', {
  marked, ids: /@[EAR]\d+/g, links: {},
  esc: text => text.replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;'),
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
