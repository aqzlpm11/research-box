async page => {
  page.setDefaultTimeout(3500);
  const errors = [];
  page.on('pageerror', error => errors.push(error.stack || String(error)));
  const originalViewport = page.viewportSize();
  const evaluateRequests = [];
  const saveRequests = [];
  const decideRequestIds = [];

  page.on('request', request => {
    if (request.method() !== 'POST') return;
    let path;
    let data;
    try {
      path = request.url();
      data = request.postDataJSON();
    } catch (error) {
      return;
    }
    if (path.endsWith('/api/owner/autocheck/tests/evaluate')) evaluateRequests.push(data);
    if (path.endsWith('/api/owner/autocheck/save')) saveRequests.push(request);
  });

  function check(ok, message) {
    if (!ok) throw new Error(message);
  }

  const hasOwn = (object, key) => Object.prototype.hasOwnProperty.call(object, key);
  const isPlainObject = value => !!value && typeof value === 'object' && !Array.isArray(value);
  const btn = (name, scope = page) => scope.getByRole('button', { name, exact: true });
  const now = () => page.waitForTimeout(40);

  async function until(predicate, message, max = 300) {
    for (let index = 0; index < max; index += 1) {
      if (await predicate()) return;
      await now();
    }
    throw new Error(message);
  }

  function unwrap(value) {
    if (value && value.result && typeof value.result === 'object' && value.id === undefined && value.rule_id === undefined) {
      return value.result;
    }
    return value;
  }

  function sameJson(actual, expected, message) {
    check(JSON.stringify(actual) === JSON.stringify(expected), message + '；实际：' + JSON.stringify(actual));
  }

  function countFromLabel(text) {
    const match = String(text).match(/(\d+)/);
    return match ? Number(match[1]) : NaN;
  }

  function isTestPost(request, endpoint) {
    if (!request || request.method() !== 'POST') return false;
    try {
      return request.url().endsWith('/api/owner/autocheck/tests/' + endpoint);
    } catch (error) {
      return false;
    }
  }

  const isDecide = response => isTestPost(response.request(), 'decide');
  const isEval = response => isTestPost(response.request(), 'evaluate');
  const isEvalRequest = request => isTestPost(request, 'evaluate');

  async function decide(action) {
    const responsePromise = page.waitForResponse(isDecide);
    await action();
    const response = await responsePromise.catch(async e=>{throw Error(e+' '+errors+' '+(await page.locator('.rt-root').innerText()).slice(-300))});
    const raw = await response.text();
    check(response.ok(), 'decide HTTP ' + response.status() + '：' + raw);
    let parsed;
    try {
      parsed = JSON.parse(raw);
    } catch (error) {
      throw new Error('decide 响应不是 JSON：' + raw);
    }
    const json = unwrap(parsed);
    let body;
    try {
      body = response.request().postDataJSON();
    } catch (error) {
      throw new Error('decide 请求体不是 JSON：' + String(error));
    }
    check(isPlainObject(body), 'decide 请求体应为对象');
    check(typeof body.request_id === 'string' && body.request_id.length > 0, 'decide 请求应带非空 request_id');
    decideRequestIds.push(body.request_id);
    check(isPlainObject(json), 'decide 响应应为对象：' + raw);
    check(typeof json.id === 'string' && json.id.length > 0, 'decide 响应应带非空 id：' + raw);
    return { body, json, raw };
  }

  async function ensureSettingsVisible() {
    const existing = page.locator('.settings-dialog:visible');
    if (await existing.isVisible()) return existing;
    await btn('Research Box 设置').click();
    const opened = page.locator('.settings-dialog:visible');
    await opened.waitFor({ state: 'visible' });
    return opened;
  }

  async function openRuleTests() {
    const settings = await ensureSettingsVisible();
    await btn('AutoCheck 规则', settings).click();
    await page.locator('.policy-rules').waitFor({ state: 'visible' });
    const trigger = settings.locator('.rule-test-button[data-rule="AC03"]');
    await trigger.waitFor({ state: 'visible' });
    await until(async () => {
      const text = (await trigger.locator('..').locator('.rule-test-status').innerText()).trim();
      return text !== '' && !text.includes('读取中');
    }, 'AC03 规则行成绩未读取完成');
    const status = (await trigger.locator('..').locator('.rule-test-status').innerText()).trim();
    const label = (await trigger.innerText()).trim();
    await trigger.click();
    const panel = page.locator('dialog.rule-tests-dialog');
    await panel.waitFor({ state: 'visible' });
    await panel.locator('.rt-head').waitFor({ state: 'visible' });
    await panel.locator('.rt-tabs').waitFor({ state: 'visible' });
    return { panel, status, label };
  }

  async function closeRuleTests(panel) {
    await panel.locator('.dialog-close').click();
    await panel.waitFor({ state: 'detached' });
    const settings = page.locator('.settings-dialog:visible');
    await settings.waitFor({ state: 'visible' });
    check(await settings.isVisible(), '关闭测试面板后设置面板应仍可见');
    return settings;
  }

  async function readPolicyRevision(panel) {
    const head = await panel.locator('.rt-head').innerText();
    const match = head.match(/策略版本\s*v(\d+)/);
    check(!!match, '测试面板应显示策略版本：' + head);
    const revision = Number(match[1]);
    check(Number.isInteger(revision) && revision > 0, '策略版本应为正整数：' + head);
    return revision;
  }

  async function waitSuccessBanner(panel, parts) {
    const banner = panel.locator('.rt-banner-success');
    await until(async () => {
      if (!(await banner.isVisible())) return false;
      const text = await banner.innerText();
      return parts.every(part => text.includes(part));
    }, '未出现预期成功提示：' + parts.join(' / '));
    return (await banner.innerText()).trim();
  }

  async function previewSample(scope) {
    const box = scope.locator('.rt-preview');
    await btn('预览送审样例', scope).click();
    await until(async () => {
      if (!(await box.isVisible())) return false;
      const text = (await box.innerText()).trim();
      return text !== '' && !text.includes('正在生成模拟预览');
    }, '模拟预览未完成');
    const text = (await box.innerText()).trim();
    check(text.includes('模拟预览'), '预览缺少“模拟预览”：' + text);
    check(text.includes('送审样例'), '预览缺少“送审样例”：' + text);
    check(text.includes('实际范围'), '预览缺少“实际范围”：' + text);
    check(text.includes('参与规则'), '预览缺少“参与规则”：' + text);
    check(text.includes('AC03'), '预览的参与规则应包含 AC03：' + text);
    check(!text.includes('预览失败'), '模拟预览不应失败：' + text);
    return text;
  }

  async function selectedOptionText(select) {
    return (await select.evaluate(element => element.options[element.selectedIndex].textContent)).trim();
  }

  async function metricRows(scope) {
    return scope.locator('table.rt-stats tbody tr').evaluateAll(rows => rows.map(row => ({
      label: row.querySelector('th').innerText.trim(),
      values: Array.from(row.querySelectorAll('td')).map(cell => cell.innerText.trim()),
    })));
  }

  const metricLabels = [
    '符合预期（正确 / 有效分母）',
    '误判（预期放过却命中）',
    '漏判（预期命中却放过）',
    '范围偏差',
    '执行错误（不计入正确率）',
  ];

  function expectMetrics(actual, expectedValues) {
    check(actual.length === metricLabels.length, '统计表应有 5 行，实际 ' + actual.length + ' 行');
    actual.forEach((row, index) => {
      check(row.label === metricLabels[index], '统计表第 ' + (index + 1) + ' 行指标应为 ' + metricLabels[index] + '，实际：' + row.label);
      sameJson(row.values, expectedValues[index], '统计表指标“' + metricLabels[index] + '”数值不符');
    });
  }

  async function changeChips(scope) {
    const texts = await scope.locator('.rt-change-summary .rt-change-chip').allInnerTexts();
    return texts.map(text => text.trim());
  }

  async function readEditorFields(scope) {
    const name = scope.locator('input[name="case-name"]');
    const basis = scope.locator('textarea[name="case-basis"]');
    const markdown = scope.locator('textarea[aria-label="变更内容 · Markdown 正文"]');
    const expect = scope.locator('select[aria-label="期望 · AC03"]');
    await name.waitFor({ state: 'visible' });
    return {
      name,
      basis,
      markdown,
      expect,
      values: {
        name: await name.inputValue(),
        basis: await basis.inputValue(),
        markdown: await markdown.inputValue(),
      },
    };
  }

  async function fillEditor(scope, fields) {
    await scope.locator('input[name="case-name"]').fill(fields.name);
    await scope.locator('textarea[aria-label="变更内容 · Markdown 正文"]').fill(fields.markdown);
    const select = scope.locator('select[aria-label="期望 · AC03"]');
    await select.selectOption(fields.expectValue);
    const expectedText = fields.expectValue === 'reject' ? '应命中' : '应放过';
    check((await selectedOptionText(select)) === expectedText, 'AC03 期望选项文字应为“' + expectedText + '”');
    await scope.locator('textarea[name="case-basis"]').fill(fields.basis);
  }

  let settings = await ensureSettingsVisible();
  const firstOpen = await openRuleTests();
  let panel = firstOpen.panel;
  await panel.locator('.rt-rule-bar').waitFor({ state: 'visible' });

  check(/^测试用例\s*0$/.test(firstOpen.label), '干净夹具下 AC03 入口按钮应显示“测试用例 0”，实际：' + firstOpen.label);
  check(firstOpen.status.includes('未评测'), '干净夹具下 AC03 状态应含“未评测”，实际：' + firstOpen.status);

  const policyRev = await readPolicyRevision(panel);
  const tabRun = () => panel.getByRole('tab', { name: /^用例与运行$/ });
  const tabPending = () => panel.getByRole('tab', { name: /^待审提案（\d+）$/ });
  const tabHistory = () => panel.getByRole('tab', { name: /^评测历史（\d+）$/ });
  const caseCard = id => panel.locator('article.rt-case-card[data-case-id="' + id + '"]');

  await tabPending().click();
  const pendingCard = panel.locator('article.rt-proposal-card[data-proposal-id]')
    .filter({ has: page.getByRole('button', { name: '审阅提案', exact: true }) })
    .first();
  await pendingCard.waitFor({ state: 'visible' });
  await until(async () => countFromLabel(await tabPending().innerText()) === 1, '干净夹具应恰有 1 条待审用例提案，实际标签：' + (await tabPending().innerText()));
  const pendingBefore = countFromLabel(await tabPending().innerText());
  const proposalId = await pendingCard.getAttribute('data-proposal-id');
  check(typeof proposalId === 'string' && proposalId.length > 0, '待审提案卡应带 proposal id');
  check(/^TP\d+$/.test(proposalId), '待审提案 id 应为 TP 编号，实际：' + proposalId);
  const pendingCardText = await pendingCard.innerText();
  check(pendingCardText.includes(proposalId), '待审提案卡应显示提案编号：' + pendingCardText);
  check(pendingCardText.includes('新增'), '待审提案卡应标明新增建议：' + pendingCardText);

  await btn('审阅提案', pendingCard).click();
  const reviewTitle = panel.locator('h3.rt-review-title');
  await reviewTitle.waitFor({ state: 'visible' });
  check((await reviewTitle.innerText()).trim() === '审阅提案 ' + proposalId, '审阅页标题应显示提案编号，实际：' + (await reviewTitle.innerText()));
  check((await panel.locator('.rt-readonly-case').count()) === 0, '待审提案审阅页不应出现只读卡');
  check((await panel.locator('.rt-draft-note').count()) === 0, '提案审阅页不应出现运行页的草稿提示');
  const pendingMeta = await panel.locator('.rt-result-meta').innerText();
  check(pendingMeta.includes('新增正式用例'), '待审提案元信息应标明新增正式用例：' + pendingMeta);
  check(pendingMeta.includes('提交时策略版本 v' + policyRev), '待审提案应基于当前策略版本 v' + policyRev + '：' + pendingMeta);

  await btn('返回提案列表', panel).click();
  await panel.locator('article.rt-proposal-card[data-proposal-id="' + proposalId + '"]')
    .getByRole('button', { name: '审阅提案', exact: true })
    .waitFor({ state: 'visible' });

  settings = await closeRuleTests(panel);

  // 只改 AC03 的未保存草稿，不点击保存策略/保存草稿。
  const ruleSelector = 'textarea[aria-label="AC03 · 规则内容"]';
  let ruleInput = settings.locator(ruleSelector);
  await ruleInput.waitFor({ state: 'visible' });
  const originalRule = await ruleInput.inputValue();
  check(originalRule.length > 0, 'AC03 已保存的原始规则文字应非空');
  check(!originalRule.includes('严格测试'), '夹具的 AC03 已保存原始规则不应含 marker');
  const draftRule = originalRule + (/[ \t\n]$/.test(originalRule) ? '' : ' ') + '严格测试';
  await ruleInput.fill(draftRule);
  check((await ruleInput.inputValue()) === draftRule, '规则草稿应保留在规则输入框中');

  const reopened = await openRuleTests();
  panel = reopened.panel;
  await panel.locator('.rt-rule-bar').waitFor({ state: 'visible' });
  const draftNote = panel.locator('.rt-draft-note');
  await draftNote.waitFor({ state: 'visible' });
  const draftNoteText = await draftNote.innerText();
  check(draftNoteText.includes('检测到未保存的规则草稿（与已保存版本不同）。'), '运行页应提示检测到未保存草稿：' + draftNoteText);
  check(await btn('填入当前草稿', draftNote).isVisible(), '草稿提示应提供“填入当前草稿”按钮');

  await tabPending().click();
  await panel.locator('article.rt-proposal-card[data-proposal-id="' + proposalId + '"]')
    .getByRole('button', { name: '审阅提案', exact: true })
    .click();
  await reviewTitle.waitFor({ state: 'visible' });
  check((await reviewTitle.innerText()).trim() === '审阅提案 ' + proposalId, '应进入待审提案审阅页');

  const reviewFields = await readEditorFields(panel);
  const originalName = reviewFields.values.name;
  const originalBasis = reviewFields.values.basis;
  const originalMarkdown = reviewFields.values.markdown;
  check(originalMarkdown.trim().length > 0, '夹具提案应带非空 Markdown 样例：' + JSON.stringify(originalMarkdown));
  const approvedName = originalName + '（库主修订）';
  const approvedBasis = originalBasis ? originalBasis + '（库主修订）' : '库主修订后的依据（虚构）';

  await reviewFields.name.fill(approvedName);
  await reviewFields.expect.selectOption('reject');
  check((await selectedOptionText(reviewFields.expect)) === '应命中', '批准时将 AC03 改为 reject 后应显示“应命中”');
  await reviewFields.basis.fill(approvedBasis);
  await previewSample(panel);

  const approveResult = await decide(() => btn('批准并采用', panel).click());
  const approveBody = approveResult.body;
  const approveJson = approveResult.json;
  check(approveBody.action === 'save', '批准提案应发送 action=save，实际：' + JSON.stringify(approveBody));
  check(approveBody.id === proposalId, '批准提案的 id 应为提案号');
  check(!hasOwn(approveBody, 'case_id'), '批准新增提案的请求不应带 case_id');
  check(!hasOwn(approveBody, 'rev'), '批准新增提案的请求不应带 rev');
  check(typeof approveBody.request_id === 'string' && approveBody.request_id.length > 0, '批准请求应带非空 request_id');
  check(approveBody.policy_rev === policyRev, '批准请求的 policy_rev 应等于面板策略版本');
  check(isPlainObject(approveBody.case), '批准请求应带 case');
  check(approveBody.case.name === approvedName, '批准请求名称应为库主修改后的名称，实际：' + approveBody.case.name);
  check(isPlainObject(approveBody.case.expect) && approveBody.case.expect.AC03 === 'reject', '批准请求的 AC03 期望应为 reject，实际：' + JSON.stringify(approveBody.case.expect));
  check(approveBody.case.basis === approvedBasis, '批准请求的依据应为库主修改后的依据，实际：' + approveBody.case.basis);
  check(isPlainObject(approveBody.case.sample) && approveBody.case.sample.op === 'experiment', '批准请求应保持样例动作为 experiment');
  check(isPlainObject(approveBody.case.sample.changes) && approveBody.case.sample.changes.markdown === originalMarkdown, '批准请求应原样保留审阅页 Markdown 样例，不追加内容');
  check(typeof approveJson.id === 'string' && approveJson.id.length > 0, '批准响应应返回正式用例编号');
  check(Number.isInteger(approveJson.rev) && approveJson.rev > 0, '批准响应应返回正整数 rev，实际：' + JSON.stringify(approveJson));
  check(approveJson.status === '已批准', '批准响应状态应为“已批准”，实际：' + JSON.stringify(approveJson));
  const caseId = approveJson.id;
  const rev1 = approveJson.rev;
  check(caseId !== proposalId, '批准的正式用例编号应不同于提案号');
  await waitSuccessBanner(panel, ['已批准提案 ' + proposalId, '已按库主修改保存']);
  check((await panel.locator('.rt-review-title').count()) === 0, '批准成功后应退出审阅页');
  await until(async () => countFromLabel(await tabPending().innerText()) === pendingBefore - 1, '批准后待审提案数量应减 1');
  const processedCard = panel.locator('article.rt-proposal-card[data-proposal-id="' + proposalId + '"]');
  await processedCard.waitFor({ state: 'visible' });
  one: {
    const processedText = await processedCard.innerText();
    check(processedText.includes('已批准'), '已处理提案卡应显示已批准状态：' + processedText);
    check(processedText.includes('查看提案'), '已处理提案卡应提供“查看提案”：' + processedText);
    check((await processedCard.getByRole('button', { name: '审阅提案', exact: true }).count()) === 0, '已处理提案不应再提供“审阅提案”');
  }

  await tabRun().click();
  await panel.locator('.rt-run-footer').waitFor({ state: 'visible' });
  settings = await closeRuleTests(panel);
  ruleInput = settings.locator(ruleSelector);
  await ruleInput.waitFor({ state: 'visible' });
  check((await ruleInput.inputValue()) === draftRule, '关闭并重开后未保存的 AC03 草稿应保留');
  check(saveRequests.length === 0, '批准/重开流程不应保存规则或草稿');

  const reopenedAfterApprove = await openRuleTests();
  panel = reopenedAfterApprove.panel;
  await panel.locator('.rt-head').waitFor({ state: 'visible' });
  await panel.locator('.rt-draft-note').waitFor({ state: 'visible' });
  const approvedCard = caseCard(caseId);
  await approvedCard.waitFor({ state: 'visible' });
  const approvedCardText = await approvedCard.innerText();
  check((await approvedCard.locator('.rt-badge').first().innerText()).trim() === caseId + ' · 修订 ' + rev1, '新正式用例首徽章应显示编号和修订 1');
  check((await approvedCard.locator('.rt-case-title strong').innerText()).trim() === approvedName, '正式用例卡应显示库主修改后的名称');
  const approvedMeta = await approvedCard.locator('.rt-case-meta').innerText();
  check(approvedMeta.includes('AC03：应命中'), '新正式用例期望应显示为 AC03：应命中，实际：' + approvedMeta);
  check(approvedMeta.includes(approvedBasis.slice(0, 60)), '正式用例卡依据应显示库主修改后的依据');
  check(await approvedCard.locator('input[data-case-check="' + caseId + '"]').isChecked(), '新正式用例默认应被纳入运行');

  await approvedCard.getByRole('button', { name: new RegExp('^修订 ' + caseId + ' ') }).click();
  const editorTitle = panel.locator('.rt-editor-title');
  await editorTitle.waitFor({ state: 'visible' });
  check((await editorTitle.innerText()).trim() === '修订正式用例 ' + caseId + ' · 基于修订 ' + rev1, '修订编辑器标题不符，实际：' + (await editorTitle.innerText()));
  const revisionFields = await readEditorFields(panel);
  check(revisionFields.values.name === approvedName, '修订编辑器名称应载入已保存值');
  check(revisionFields.values.basis === approvedBasis, '修订编辑器依据应载入已保存值');
  check(revisionFields.values.markdown === originalMarkdown, '修订编辑器 Markdown 应载入原值');
  await revisionFields.expect.selectOption('allow');
  check((await selectedOptionText(revisionFields.expect)) === '应放过', '修订时将 AC03 改为 allow 后应显示“应放过”');
  await previewSample(panel);

  const reviseResult = await decide(() => btn('保存为修订（基于修订 ' + rev1 + '）', panel).click());
  const reviseBody = reviseResult.body;
  const reviseJson = reviseResult.json;
  check(reviseBody.action === 'save', '保存修订应发送 action=save');
  check(reviseBody.case_id === caseId, '修订请求 case_id 应为 ' + caseId + '，实际：' + JSON.stringify(reviseBody));
  check(reviseBody.rev === rev1, '修订请求 rev 应为 ' + rev1 + '，实际：' + JSON.stringify(reviseBody));
  check(!hasOwn(reviseBody, 'id'), '正式用例修订请求不应带提案 id 字段');
  check(typeof reviseBody.request_id === 'string' && reviseBody.request_id.length > 0, '修订请求应带非空 request_id');
  check(reviseBody.request_id !== approveBody.request_id, '修订应使用新的 request_id');
  check(reviseBody.policy_rev === policyRev, '修订请求 policy_rev 应等于面板策略版本');
  check(isPlainObject(reviseBody.case), '修订请求应带 case');
  check(reviseBody.case.name === approvedName, '修订应保留名称');
  check(isPlainObject(reviseBody.case.expect) && reviseBody.case.expect.AC03 === 'allow', '修订后 AC03 期望应为 allow');
  check(reviseBody.case.basis === approvedBasis, '修订应保留库主修改后的依据');
  check(isPlainObject(reviseBody.case.sample) && reviseBody.case.sample.op === 'experiment', '修订应保留 experiment 样例');
  check(isPlainObject(reviseBody.case.sample.changes) && reviseBody.case.sample.changes.markdown === originalMarkdown, '修订应保留原 Markdown 样例');
  check(reviseJson.id === caseId, '修订响应 id 应与用例编号一致');
  check(Number.isInteger(reviseJson.rev) && reviseJson.rev === rev1 + 1, '修订响应 rev 应递增为 ' + (rev1 + 1) + '，实际：' + reviseJson.rev);
  check(reviseJson.status === '已批准', '修订响应状态应为“已批准”，实际：' + reviseJson.status);
  const rev2 = reviseJson.rev;
  await waitSuccessBanner(panel, ['已保存正式用例 ' + caseId + ' 的修订 ' + rev2]);
  await until(async () => (await approvedCard.locator('.rt-badge').first().innerText()).trim() === caseId + ' · 修订 ' + rev2, '修订成功后卡片首徽章应更新为修订 ' + rev2);
  const revisedCard = caseCard(caseId);
  check((await revisedCard.locator('.rt-case-meta').innerText()).includes('AC03：应放过'), '修订后卡片应显示 AC03：应放过');
  check(await revisedCard.locator('input[data-case-check="' + caseId + '"]').isChecked(), '修订后用例仍应被纳入运行');
  await panel.locator('.rt-draft-note').waitFor({ state: 'visible' });

  await btn('新增正式用例', panel).click();
  await panel.locator('.rt-editor-title').waitFor({ state: 'visible' });
  check((await panel.locator('.rt-editor-title').innerText()).trim() === '新增正式用例', '应进入直接新增正式用例编辑器');
  const addFields = {
    name: '待移除例',
    markdown: '# 移除样例',
    basis: '虚构依据（仅用于移除测试）',
    expectValue: 'allow',
  };
  await fillEditor(panel, addFields);
  await previewSample(panel);

  const addResult = await decide(() => btn('保存新增正式用例', panel).click());
  const addBody = addResult.body;
  const addJson = addResult.json;
  check(addBody.action === 'save', '直接新增应发送 action=save');
  check(!hasOwn(addBody, 'id') && !hasOwn(addBody, 'case_id') && !hasOwn(addBody, 'rev'), '直接新增请求不应带 id/case_id/rev');
  check(typeof addBody.request_id === 'string' && addBody.request_id.length > 0, '新增请求应带非空 request_id');
  check(addBody.request_id !== approveBody.request_id && addBody.request_id !== reviseBody.request_id, '直接新增应使用新的 request_id');
  check(addBody.policy_rev === policyRev, '新增请求 policy_rev 应等于面板策略版本');
  check(isPlainObject(addBody.case), '新增请求应带 case');
  check(addBody.case.name === '待移除例', '新增请求名称应为待移除例');
  check(addBody.case.basis === addFields.basis, '新增请求依据应为输入值且未被改写');
  check(isPlainObject(addBody.case.expect), '新增请求应带 expect');
  check(Object.keys(addBody.case.expect).sort().join(',') === 'AC03' && addBody.case.expect.AC03 === 'allow', '新增用例应仅设置 AC03=allow，实际：' + JSON.stringify(addBody.case.expect));
  check(isPlainObject(addBody.case.sample) && addBody.case.sample.op === 'experiment', '新增请求样例动作应为默认 experiment');
  check(isPlainObject(addBody.case.sample.changes) && addBody.case.sample.changes.markdown === '# 移除样例', '新增请求应提交输入框中的 Markdown 原值');
  check(typeof addJson.id === 'string' && addJson.id.length > 0 && addJson.id !== caseId, '新增响应应分配新的正式用例编号');
  check(Number.isInteger(addJson.rev) && addJson.rev > 0, '新增响应应返回正整数 rev');
  check(addJson.status === '已批准', '新增响应状态应为“已批准”，实际：' + addJson.status);
  const addedId = addJson.id;
  const addedRev = addJson.rev;
  await waitSuccessBanner(panel, ['已新增正式用例 ' + addedId + '（修订 ' + addedRev + '）：待移除例']);
  let addedCard = caseCard(addedId);
  await addedCard.waitFor({ state: 'visible' });
  check((await addedCard.locator('.rt-badge').first().innerText()).trim() === addedId + ' · 修订 ' + addedRev, '新增卡首徽章应显示编号与修订');
  const addedCardText = await addedCard.innerText();
  check(addedCardText.includes('AC03：应放过'), '新增卡应显示 AC03：应放过');
  check(addedCardText.includes(addFields.basis), '新增卡应显示输入的人工依据');
  check((await caseCard(caseId).locator('.rt-badge').first().innerText()).trim() === caseId + ' · 修订 ' + rev2, '新增另一条用例后原用例卡仍应保留修订 ' + rev2);
  await panel.locator('.rt-draft-note').waitFor({ state: 'visible' });

  addedCard = caseCard(addedId);
  await addedCard.getByRole('button', { name: new RegExp('^移除 ' + addedId + ' ') }).click();
  const dangerText = addedCard.locator('.rt-danger-text');
  await dangerText.waitFor({ state: 'visible' });
  check((await dangerText.innerText()).trim() === '确认移除？旧评测保留。', '确认移除文案不符，实际：' + (await dangerText.innerText()));
  check(await btn('确认移除', addedCard).isVisible(), '移除确认区应出现“确认移除”');
  check(await btn('取消', addedCard).isVisible(), '移除确认区应出现“取消”');

  const removeResult = await decide(() => caseCard(addedId).getByRole('button', { name: '确认移除', exact: true }).click());
  const removeBody = removeResult.body;
  const removeJson = removeResult.json;
  check(removeBody.action === 'remove', '确认移除应发送 action=remove');
  check(removeBody.case_id === addedId, '移除请求 case_id 应为 ' + addedId);
  check(removeBody.rev === addedRev, '移除请求 rev 应为 ' + addedRev);
  check(typeof removeBody.request_id === 'string' && removeBody.request_id.length > 0, '移除请求应带非空 request_id');
  check(!decideRequestIds.slice(0, -1).includes(removeBody.request_id), '确认移除应使用新的 request_id');
  check(removeBody.policy_rev === policyRev, '移除请求 policy_rev 应等于面板策略版本');
  check(!hasOwn(removeBody, 'case') && !hasOwn(removeBody, 'id'), '移除请求不应带 case 或提案 id');
  check(removeJson.id === addedId, '移除响应 id 应为被移除的用例编号');
  check(Number.isInteger(removeJson.rev), '移除响应应返回整数 rev');
  check(removeJson.status === '已移除', '移除响应状态应为“已移除”，实际：' + removeJson.status);
  await waitSuccessBanner(panel, ['已移除正式用例 ' + addedId, '旧评测仍保留为历史']);
  await until(async () => (await caseCard(addedId).count()) === 0, '移除成功后新增用例卡应消失');
  check((await caseCard(caseId).locator('.rt-badge').first().innerText()).trim() === caseId + ' · 修订 ' + rev2, '移除另一条用例不应改变正式用例 ' + caseId + ' 的修订 ' + rev2);
  await panel.locator('.rt-draft-note').waitFor({ state: 'visible' });

  settings = await closeRuleTests(panel);
  ruleInput = settings.locator(ruleSelector);
  await ruleInput.waitFor({ state: 'visible' });
  check((await ruleInput.inputValue()) === draftRule, '多轮新增、修订、移除后未保存草稿仍应保留');
  check(saveRequests.length === 0, '新增、修订、移除正式用例均不应保存规则或草稿');

  const beforeBaseline = await openRuleTests();
  panel = beforeBaseline.panel;
  await panel.locator('.rt-draft-note').waitFor({ state: 'visible' });
  await caseCard(caseId).waitFor({ state: 'visible' });
  const candidateCheck = () => panel.locator('input[aria-label="与候选规则对比"]');
  check(!(await candidateCheck().isChecked()), '基线运行前候选对比不应勾选');
  check(await caseCard(caseId).locator('input[data-case-check="' + caseId + '"]').isChecked(), '唯一正式用例应已选择');
  check((await panel.locator('article.rt-temp-card').count()) === 0, '基线运行前不应有临时用例');
  const status0 = (await panel.locator('.rt-run-status').innerText()).trim();
  check(status0.includes('已选择：正式用例 1 条、临时用例 0 条；仅当前策略，最多 1 次调用。'), '基线运行前状态提示不符，实际：' + status0);

  let abortFirst = true;
  const evaluatePattern = /\/api\/owner\/autocheck\/tests\/evaluate$/;
  const routeHandler = async route => {
    if (isEvalRequest(route.request())) {
      if (abortFirst) {
        abortFirst = false;
        await route.abort('failed');
        return;
      }
      await route.continue();
      return;
    }
    await route.continue();
  };
  await page.route(evaluatePattern, routeHandler);

  await btn('运行评测…', panel).click();
  const confirm1 = panel.locator('.rt-confirm');
  await confirm1.waitFor({ state: 'visible' });
  const confirm1Text = await confirm1.innerText();
  check(confirm1Text.includes('确认运行评测'), '确认区应显示“确认运行评测”：' + confirm1Text);
  check(confirm1Text.includes('正式用例 1 条、临时用例 0 条'), '确认区应列明正式 1 条、临时 0 条：' + confirm1Text);
  check(confirm1Text.includes('仅运行当前策略。'), '未勾选候选时确认区应说明仅运行当前策略：' + confirm1Text);
  check(confirm1Text.includes('最多 1 次模型调用'), '基线确认区应说明最多 1 次调用：' + confirm1Text);
  check(confirm1Text.includes('可能产生 API 费用'), '确认区应提示可能产生 API 费用：' + confirm1Text);
  check(await btn('确认运行（最多 1 次调用）', panel).isVisible(), '应显示“确认运行（最多 1 次调用）”按钮');

  await btn('确认运行（最多 1 次调用）', panel).click();
  const runError = panel.locator('.rt-run-error');
  await runError.waitFor({ state: 'visible' });
  const runErrorText = await runError.innerText();
  check(runErrorText.includes('评测未完成：'), '网络中断后应显示评测未完成错误：' + runErrorText);
  check(runErrorText.includes('可点击“用同一请求号重试”原样重试'), '网络中断后应说明可同号重试：' + runErrorText);
  check(runErrorText.includes('不会重复计费或重复生成评测'), '网络中断后应说明同号去重语义：' + runErrorText);
  check(await btn('用同一请求号重试', runError).isVisible(), '错误区应提供“用同一请求号重试”按钮');
  await until(() => evaluateRequests.length >= 1, '首次 evaluate 请求未被记录');
  const firstBody = evaluateRequests[0];
  check(isPlainObject(firstBody), '首次基线 evaluate 请求体应为对象');
  check(typeof firstBody.request_id === 'string' && firstBody.request_id.length > 0, '基线请求应带非空 request_id');
  check(firstBody.rule_id === 'AC03', '基线请求 rule_id 应为 AC03');
  sameJson(firstBody.case_ids, [caseId], '基线请求 case_ids 应只含当前正式用例');
  check(firstBody.policy_rev === policyRev, '基线请求 policy_rev 应等于面板策略版本');
  check(!hasOwn(firstBody, 'temporary') && !hasOwn(firstBody, 'candidate') && !hasOwn(firstBody, 'all'), '纯基线请求不应带 temporary/candidate/all');
  check(Object.keys(firstBody).sort().join(',') === 'case_ids,policy_rev,request_id,rule_id', '首次基线请求顶层字段不符：' + Object.keys(firstBody).join(','));
  const rid1 = firstBody.request_id;

  const retryResponsePromise = page.waitForResponse(isEval);
  await btn('用同一请求号重试', runError).click();
  const retryResponse = await retryResponsePromise;
  const retryRaw = await retryResponse.text();
  check(retryResponse.ok(), '同号重试 HTTP ' + retryResponse.status() + '：' + retryRaw);
  await until(() => evaluateRequests.length >= 2, '同号重试未记录到第二次 evaluate 请求');
  let parsedEval1;
  try {
    parsedEval1 = JSON.parse(retryRaw);
  } catch (error) {
    throw new Error('同号重试响应不是 JSON：' + retryRaw);
  }
  const eval1 = unwrap(parsedEval1);
  const retryBody = evaluateRequests[1];
  sameJson(retryBody, firstBody, '同号重试应原样重用首次请求体');
  check(retryBody.request_id === rid1, '同号重试 request_id 应保持为 ' + rid1);
  check(isPlainObject(eval1), '同号重试响应应为评测对象');
  check(typeof eval1.id === 'string' && eval1.id.length > 0, '评测响应应带非空 EV 编号');
  const eval1Id = eval1.id;
  check(eval1.rule_id === 'AC03', '评测响应 rule_id 应为 AC03');
  check(eval1.calls === 1, '基线评测实际 calls 应为 1，实际：' + JSON.stringify(eval1.calls));
  check(eval1.current === true, '刚完成基线评测 current 应为 true');
  check(eval1.policy_rev === policyRev, '评测响应 policy_rev 应等于面板策略版本');
  await page.unroute(evaluatePattern, routeHandler);

  const res1 = panel.locator('.rt-result[data-evaluation-id="' + eval1Id + '"]');
  await res1.waitFor({ state: 'visible' });
  const title1 = (await res1.locator('.rt-result-title').innerText()).trim();
  check(title1.includes(eval1Id) && title1.includes('评测结果') && !title1.includes('历史只读'), '基线结果标题应含 EV 编号与“评测结果”且非只读：' + title1);
  check((await res1.locator('.rt-candidate-diff').count()) === 0, '纯基线结果不应显示候选规则对比');
  check((await res1.locator('section.rt-group[data-group="temporary"]').count()) === 0, '纯基线结果不应显示临时用例组');
  check((await panel.locator('.rt-run-actions').count()) === 0, '结果页不应显示运行操作栏');
  check((await panel.getByRole('button', { name: '运行评测…', exact: true }).count()) === 0, '结果页不应提供“运行评测…”按钮');
  check(await btn('返回用例与运行', panel).isVisible(), '结果页应提供返回入口');
  const meta1 = await res1.locator('.rt-result-meta').innerText();
  check(meta1.includes('实际调用 1 次'), '基线结果元信息应显示实际调用 1 次：' + meta1);
  check(meta1.includes('当前有效'), '基线结果元信息应显示当前有效：' + meta1);
  check(meta1.includes('策略 v' + policyRev), '基线结果元信息应显示策略 v' + policyRev + '：' + meta1);

  const formal1 = res1.locator('section.rt-group[data-group="formal"]');
  await formal1.waitFor({ state: 'visible' });
  check((await formal1.locator('h4').first().innerText()).trim() === '正式用例', '基线正式组标题应为“正式用例”');
  const count1 = await formal1.locator('.rt-group-count').innerText();
  check(count1.includes('样例 1 条') && count1.includes('断言 1 条') && count1.includes('实际调用 1 次'), '基线正式组计数不符：' + count1);
  const heads1 = (await formal1.locator('table.rt-stats thead th').allInnerTexts()).map(text => text.trim());
  sameJson(heads1, ['指标', '当前策略（基线）'], '基线统计表应只有当前策略列');
  expectMetrics(await metricRows(formal1), [['1/1'], ['0'], ['0'], ['0'], ['0']]);
  const notes1 = (await formal1.locator('p.rt-note').allInnerTexts()).map(text => text.trim());
  sameJson(notes1, ['正确率只以有效断言为分母；执行错误不计入正确率。'], '基线正式组应只有固定的分母说明');
  check(!notes1.join(' ').includes('存在 0/0 的分母'), '有有效断言时不应显示 0/0 警告');
  sameJson(await changeChips(formal1), ['退化 0', '改善 0', '其他变化 0', '不变 0', '错误 0', '单侧 1'], '无候选基线运行的六个变化计数应为五个 0 和一个单侧');
  const single1 = formal1.locator('.rt-category[data-change="单侧"] .rt-assertion');
  check((await single1.count()) === 1, '基线正式组应恰有 1 条单侧断言');
  check((await single1.first().locator('.rt-change-pill').innerText()).trim() === '单侧', '基线断言变化徽标应为“单侧”');
  check((await single1.first().locator('.rt-assert-outcome').innerText()).trim() === '应放过 · 放过 → 未运行', '基线单侧断言应显示应放过且候选侧未运行');

  await btn('返回用例与运行', panel).click();
  await panel.locator('.rt-run-footer').waitFor({ state: 'visible' });
  await panel.locator('.rt-draft-note').waitFor({ state: 'visible' });
  check(await caseCard(caseId).locator('input[data-case-check="' + caseId + '"]').isChecked(), '返回用例页后正式用例应仍被选择');
  check(!(await candidateCheck().isChecked()), '返回用例页后候选对比仍不应勾选');
  const before2 = evaluateRequests.length;

  await btn('运行评测…', panel).click();
  const confirm2 = panel.locator('.rt-confirm');
  await confirm2.waitFor({ state: 'visible' });
  const confirm2Text = await confirm2.innerText();
  check(confirm2Text.includes('最多 1 次模型调用'), '第二次基线确认区应说明最多 1 次调用：' + confirm2Text);
  check(confirm2Text.includes('仅运行当前策略。'), '第二次基线确认区应说明仅运行当前策略：' + confirm2Text);
  check(confirm2Text.includes('正式用例 1 条、临时用例 0 条'), '第二次基线确认区应列明正式 1 条、临时 0 条：' + confirm2Text);
  const response2Promise = page.waitForResponse(isEval);
  await btn('确认运行（最多 1 次调用）', panel).click();
  const response2 = await response2Promise;
  const raw2 = await response2.text();
  check(response2.ok(), '第二次基线评测 HTTP ' + response2.status() + '：' + raw2);
  await until(() => evaluateRequests.length > before2, '第二次基线运行未记录到新 evaluate 请求');
  let parsedEval2;
  try {
    parsedEval2 = JSON.parse(raw2);
  } catch (error) {
    throw new Error('第二次基线评测响应不是 JSON：' + raw2);
  }
  const eval2 = unwrap(parsedEval2);
  const body2 = evaluateRequests[before2];
  check(isPlainObject(body2), '第二次基线请求体应为对象');
  check(isPlainObject(eval2), '第二次基线响应应为评测对象');
  check(typeof eval2.id === 'string' && eval2.id.length > 0 && eval2.id !== eval1Id, '有意复测应返回新的 EV 编号，实际：' + JSON.stringify(eval2.id));
  const eval2Id = eval2.id;
  check(eval2.calls === 1, '第二次基线实际 calls 应为 1');
  check(eval2.current === true, '第二次基线 current 应为 true');
  check(eval2.rule_id === 'AC03', '第二次基线 rule_id 应为 AC03');
  sameJson(body2.case_ids, [caseId], '第二次基线 case_ids 应仍只含当前正式用例');
  check(!hasOwn(body2, 'temporary') && !hasOwn(body2, 'candidate') && !hasOwn(body2, 'all'), '第二次基线请求不应带 temporary/candidate/all');
  check(body2.policy_rev === policyRev, '第二次基线 policy_rev 应等于面板策略版本');
  check(typeof body2.request_id === 'string' && body2.request_id.length > 0 && body2.request_id !== rid1, '有意复测应使用不同于首次基线的 request_id');
  check(Object.keys(body2).sort().join(',') === 'case_ids,policy_rev,request_id,rule_id', '第二次基线请求顶层字段不符：' + Object.keys(body2).join(','));

  const res2 = panel.locator('.rt-result[data-evaluation-id="' + eval2Id + '"]');
  await res2.waitFor({ state: 'visible' });
  const meta2 = await res2.locator('.rt-result-meta').innerText();
  check(meta2.includes('实际调用 1 次') && meta2.includes('当前有效'), '第二次基线元信息应显示实际调用 1 次且当前有效：' + meta2);
  const formal2 = res2.locator('section.rt-group[data-group="formal"]');
  await formal2.waitFor({ state: 'visible' });
  expectMetrics(await metricRows(formal2), [['1/1'], ['0'], ['0'], ['0'], ['0']]);
  check((await res2.locator('.rt-candidate-diff').count()) === 0, '第二次基线结果不应显示候选对比');
  check((await res2.locator('section.rt-group[data-group="temporary"]').count()) === 0, '第二次基线结果不应显示临时组');
  check(await btn('返回用例与运行', panel).isVisible(), '第二次基线结果应可返回用例与运行');

  await btn('返回用例与运行', panel).click();
  await panel.locator('.rt-run-footer').waitFor({ state: 'visible' });
  occupancy: {
    check(await candidateCheck().isVisible(), '返回后应可见候选对比选择框');
    check(!(await candidateCheck().isChecked()), '填入草稿前候选对比不应勾选');
    const draftBox = panel.locator('.rt-draft-note');
    await draftBox.waitFor({ state: 'visible' });
    await btn('填入当前草稿', draftBox).click();
  }
  await until(() => candidateCheck().isChecked(), '点击“填入当前草稿”后候选对比应被勾选');
  const candidateTextarea = panel.locator('textarea[aria-label="候选规则文字"]');
  await candidateTextarea.waitFor({ state: 'visible' });
  check((await candidateTextarea.inputValue()) === draftRule, '候选规则输入框应填入完整未保存草稿');
  const originNote = panel.locator('.rt-candidate-section .rt-note').filter({ hasText: '候选来源：' });
  await originNote.waitFor({ state: 'visible' });
  const originNoteText = await originNote.innerText();
  check(originNoteText.includes('候选来源：编辑中的规则草稿（未保存）'), '候选来源应标明编辑中的未保存草稿：' + originNoteText);
  check(originNoteText.includes('（仅本次对比，不保存规则）'), '候选说明应明确仅本次对比不保存规则：' + originNoteText);
  const scopeSummary = panel.locator('.rt-scope-details summary').first();
  check((await scopeSummary.innerText()).trim().startsWith('候选适用范围：'), '候选范围摘要应以“候选适用范围：”开头');
  check((await panel.locator('.rt-scope-details input[type="checkbox"]:checked').count()) > 0, '草稿快照应选中至少一个候选范围');

  await btn('添加临时用例', panel).click();
  await panel.locator('.rt-editor-title').waitFor({ state: 'visible' });
  check((await panel.locator('.rt-editor-title').innerText()).trim() === '添加临时用例', '应进入添加临时用例编辑器');
  const tempMarkdown = '# 临时复核\n仅用于本次对比。';
  const tempExpectation = '临时人工依据（虚构）';
  const tempFields = {
    name: '临时反例',
    markdown: tempMarkdown,
    basis: tempExpectation,
    expectValue: 'reject',
  };
  await fillEditor(panel, tempFields);
  const evalBeforeTemp = evaluateRequests.length;
  await btn('加入临时用例', panel).click();
  const tempCard = panel.locator('article.rt-temp-card[data-temp-id]').first();
  await tempCard.waitFor({state:'visible'}).catch(async e=>{throw Error(e+' '+errors+' '+(await panel.innerText()).slice(-480))})
  await waitSuccessBanner(panel, ['已加入临时用例（未纳入正式集，不计正式成绩）。']);
  check(evaluateRequests.length === evalBeforeTemp, '加入临时用例只应本地保存，不应调用 evaluate');
  const tempBadgeTexts = (await tempCard.locator('.rt-badge').allInnerTexts()).map(text => text.trim());
  check(tempBadgeTexts.includes('临时 · 未纳入正式集'), '临时用例卡应显示“临时 · 未纳入正式集”徽章，实际：' + JSON.stringify(tempBadgeTexts));
  const tempCardText = await tempCard.innerText();
  check(tempCardText.includes('临时反例'), '临时用例卡应显示名称');
  check(tempCardText.includes('AC03：应命中'), '临时用例卡应显示 AC03：应命中');
  check(tempCardText.includes(tempExpectation), '临时用例卡应显示临时人工依据');
  check(!tempCardText.includes('未包含 AC03 的期望'), '临时用例已含当前规则期望，不应提示缺少规则期望');
  check(await tempCard.locator('input[data-temp-check]').isChecked(), '新增临时用例默认应被纳入运行');
  check(await caseCard(caseId).locator('input[data-case-check="' + caseId + '"]').isChecked(), '添加临时用例后正式用例仍应被选择');
  const status1 = (await panel.locator('.rt-run-status').innerText()).trim();
  check(status1.includes('已选择：正式用例 1 条、临时用例 1 条；含候选对比，最多 4 次调用。'), '候选+临时运行前应提示最多 4 次调用，实际：' + status1);

  await btn('运行评测…', panel).click();
  const confirm3 = panel.locator('.rt-confirm');
  await confirm3.waitFor({ state: 'visible' });
  const confirm3Text = await confirm3.innerText();
  check(confirm3Text.includes('确认运行评测'), '候选运行确认区应显示标题：' + confirm3Text);
  check(confirm3Text.includes('正式用例 1 条、临时用例 1 条'), '候选运行确认区应列明正式 1 条、临时 1 条：' + confirm3Text);
  check(confirm3Text.includes('含候选对比，两侧各运行一次。'), '勾选候选后确认区应说明两侧各运行一次：' + confirm3Text);
  check(confirm3Text.includes('最多 4 次模型调用。'), '候选运行确认区应说明最多 4 次模型调用：' + confirm3Text);
  check(confirm3Text.includes('可能产生 API 费用'), '候选运行确认区应提示可能产生 API 费用：' + confirm3Text);
  check(await btn('确认运行（最多 4 次调用）', panel).isVisible(), '应显示“确认运行（最多 4 次调用）”按钮');
  const before3 = evaluateRequests.length;

  const response3Promise = page.waitForResponse(isEval);
  await btn('确认运行（最多 4 次调用）', panel).click();
  const response3 = await response3Promise;
  const raw3 = await response3.text();
  check(response3.ok(), '候选+临时评测 HTTP ' + response3.status() + '：' + raw3);
  await until(() => evaluateRequests.length > before3, '候选+临时运行未记录到新 evaluate 请求');
  let parsedEval3;
  try {
    parsedEval3 = JSON.parse(raw3);
  } catch (error) {
    throw new Error('候选+临时评测响应不是 JSON：' + raw3);
  }
  const eval3 = unwrap(parsedEval3);
  const body3 = evaluateRequests[before3];
  check(isPlainObject(eval3) && typeof eval3.id === 'string' && eval3.id.length > 0, '候选+临时评测响应应带非空 EV 编号');
  const eval3Id = eval3.id;
  check(eval3Id !== eval1Id && eval3Id !== eval2Id, '候选+临时评测应返回新的 EV 编号');
  check(eval3.calls === 4, '候选+临时评测实际 calls 应为 4，实际：' + JSON.stringify(eval3.calls));
  check(eval3.rule_id === 'AC03', '候选+临时评测响应 rule_id 应为 AC03');
  check(isPlainObject(eval3.candidate) && eval3.candidate.text === draftRule, '评测响应应回显含 marker 的候选文字');
  check(eval3.policy_rev === policyRev, '候选+临时评测响应 policy_rev 应等于面板策略版本');

  check(isPlainObject(body3), '候选+临时请求体应为对象');
  check(body3.rule_id === 'AC03', '候选+临时请求 rule_id 应为 AC03');
  sameJson(body3.case_ids, [caseId], '候选+临时请求 case_ids 应仅含正式用例');
  check(Array.isArray(body3.temporary) && body3.temporary.length === 1, '候选+临时请求应带 1 条 temporary');
  const tempCase = body3.temporary[0];
  check(isPlainObject(tempCase), 'temporary[0] 应为纯对象');
  check(tempCase.name === '临时反例', 'temporary[0] 名称应为临时反例');
  check(isPlainObject(tempCase.expect) && !Array.isArray(tempCase.expect), 'temporary[0].expect 应为普通对象');
  check(Object.keys(tempCase.expect).sort().join(',') === 'AC03' && tempCase.expect.AC03 === 'reject', 'temporary[0] 应只含 AC03=reject，实际：' + JSON.stringify(tempCase.expect));
  check(tempCase.basis === tempExpectation, 'temporary[0] 应原样保留人工依据');
  check(isPlainObject(tempCase.sample) && tempCase.sample.op === 'experiment', 'temporary[0] 样例动作应为 experiment');
  check(isPlainObject(tempCase.sample.changes) && tempCase.sample.changes.markdown === tempMarkdown, 'temporary[0] Markdown 应保留换行与原值');
  check(!hasOwn(tempCase, 'id') && !hasOwn(tempCase, 'active'), 'temporary 项不应带临时 id 或 active 字段');
  check(Object.keys(tempCase).sort().join(',') === 'basis,expect,name,sample', 'temporary[0] 顶层字段不符：' + Object.keys(tempCase).join(','));
  check(isPlainObject(body3.candidate), 'body3.candidate 应为普通对象');
  check(typeof body3.candidate.text === 'string' && body3.candidate.text === draftRule, 'body3.candidate.text 应原样等于含未保存 marker 的草稿');
  check(!hasOwn(body3.candidate, 'id') && !hasOwn(body3.candidate, 'enabled'), '候选草稿请求不应带规则 id 或 enabled');
  check(Object.keys(body3.candidate).join(',') === 'text', '仅改文字时候选 payload 应只含 text，实际键：' + Object.keys(body3.candidate).join(','));
  check(!hasOwn(body3, 'all') && !hasOwn(body3, 'id'), '候选+临时请求不应带 all 或提案 id');
  check(typeof body3.request_id === 'string' && body3.request_id.length > 0, '候选+临时请求应带非空 request_id');
  check(body3.request_id !== rid1 && body3.request_id !== body2.request_id && !decideRequestIds.includes(body3.request_id), '候选+临时运行应使用新的 request_id');
  check(body3.policy_rev === policyRev, '候选+临时请求 policy_rev 应等于面板策略版本');
  check(Object.keys(body3).sort().join(',') === 'candidate,case_ids,policy_rev,request_id,rule_id,temporary', '候选+临时请求顶层字段不符：' + Object.keys(body3).join(','));

  const res3 = panel.locator('.rt-result[data-evaluation-id="' + eval3Id + '"]');
  await res3.waitFor({ state: 'visible' });
  const title3 = (await res3.locator('.rt-result-title').innerText()).trim();
  check(title3.includes(eval3Id) && title3.includes('当前策略与候选对比') && !title3.includes('历史只读'), '候选结果标题应含 EV 编号与“当前策略与候选对比”且非只读：' + title3);
  const meta3 = await res3.locator('.rt-result-meta').innerText();
  check(meta3.includes('实际调用 4 次'), '候选结果元信息应显示实际调用 4 次：' + meta3);
  check(meta3.includes('策略 v' + policyRev), '候选结果元信息应显示策略 v' + policyRev + '：' + meta3);
  check(meta3.includes('当前有效'), '新候选结果元信息应显示当前有效：' + meta3);
  const result3Text = await res3.innerText();
  check(result3Text.includes('本次包含临时用例（未纳入正式集）'), '候选结果应说明包含临时用例');
  check((await res3.locator('.rt-mismatch').count()) === 0 && !result3Text.includes('旧评测已失效'), '新评测不应显示失效或不匹配提示');
  check((await panel.locator('.rt-run-actions').count()) === 0 && (await panel.getByRole('button', { name: '运行评测…', exact: true }).count()) === 0, '候选结果页不应保留运行操作');

  await page.screenshot({path:'tests-compare.png'});
  const diff = res3.locator('section.rt-candidate-diff');
  await diff.waitFor({ state: 'visible' });
  check((await diff.locator('h4').innerText()).trim() === '本次对比的规则修改', '候选结果顶部应显示“本次对比的规则修改”');
  const diffCards = diff.locator('.rt-diff-grid .rt-diff-card');
  check((await diffCards.count()) === 2, '规则差异区应有两张原文卡');
  const leftHead = (await diffCards.nth(0).locator('h5').innerText()).trim();
  const rightHead = (await diffCards.nth(1).locator('h5').innerText()).trim();
  check(leftHead.includes('当前规则（基线） · AC03'), '差异左卡应标明当前规则基线 AC03：' + leftHead);
  check(rightHead.includes('候选规则'), '差异右卡应标明候选规则：' + rightHead);
  const leftRuleText = await diffCards.nth(0).locator('.rt-pre').textContent();
  const rightRuleText = await diffCards.nth(1).locator('.rt-pre').textContent();
  check(leftRuleText === originalRule && !leftRuleText.includes('严格测试'), '差异左卡应原样显示已保存的不含 marker 的当前规则');
  check(rightRuleText === draftRule && rightRuleText.includes('严格测试'), '差异右卡应原样显示含 marker 的候选草稿');
  const rangeNote = diff.locator('p.rt-note').filter({ hasText: '实际范围对比：' });
  await rangeNote.waitFor({ state: 'visible' });
  const rangeNoteText = await rangeNote.innerText();
  check(rangeNoteText.includes('实际范围对比：') && rangeNoteText.includes('（未变）'), '仅改文字时实际范围对比应标明未变：' + rangeNoteText);

  const formal3 = res3.locator('section.rt-group[data-group="formal"]');
  await formal3.waitFor({ state: 'visible' });
  check((await formal3.locator('h4').first().innerText()).trim() === '正式用例', '候选正式组标题应为“正式用例”');
  const count3 = await formal3.locator('.rt-group-count').innerText();
  check(count3.includes('样例 1 条') && count3.includes('断言 1 条') && count3.includes('实际调用 2 次'), '候选正式组计数不符：' + count3);
  sameJson((await formal3.locator('table.rt-stats thead th').allInnerTexts()).map(text => text.trim()), ['指标', '当前策略（基线）', '候选规则'], '候选统计表应含当前策略与候选两列');
  expectMetrics(await metricRows(formal3), [
    ['1/1', '0/1'],
    ['0', '1'],
    ['0', '0'],
    ['0', '0'],
    ['0', '0'],
  ]);
  sameJson(await changeChips(formal3), ['退化 1', '改善 0', '其他变化 0', '不变 0', '错误 0', '单侧 0'], '正式样例应恰有一条退化');
  const formalAssertion = formal3.locator('.rt-category[data-change="退化"] .rt-assertion').first();
  check((await formal3.locator('.rt-category[data-change="退化"] .rt-assertion').count()) >= 1, '正式组应有退化断言');
  check((await formalAssertion.locator('.rt-change-pill').innerText()).trim() === '退化', '正式断言变化徽标应为退化');
  const fSummary = await formalAssertion.locator('summary').innerText();
  check(fSummary.includes('AC03') && fSummary.includes(approvedName), '正式退化断言摘要应包含规则号与名称：' + fSummary);
  check((await formalAssertion.locator('.rt-assert-outcome').innerText()).trim() === '应放过 · 放过 → 命中', '正式退化断言应显示应放过、放过 → 命中');
  check(!(await formalAssertion.locator('.rt-detail').isVisible()), '断言详情初始应收起');
  await formalAssertion.locator('summary').click();
  await formalAssertion.locator('.rt-detail').waitFor({ state: 'visible' });
  const fText = await formalAssertion.locator('.rt-detail').innerText();
  const fRaw = await formalAssertion.locator('.rt-detail').textContent();
  check(fText.includes('测试输入（模拟样例）'), '正式断言详情应显示测试输入标题');
  check(fRaw.includes(originalMarkdown), '正式断言详情应原样展示正式用例 Markdown');
  check(fRaw.includes(approvedBasis), '正式断言详情应展示库主修改后的人工依据');
  check(fText.includes('正式用例'), '正式断言详情应标明正式用例分组');
  check(fText.includes(caseId + ' · 修订 ' + rev2), '正式断言详情应展示编号与最新修订 ' + rev2);
  check(fText.includes('AC03'), '正式断言详情应包含规则号 AC03');
  check(fText.includes('应放过'), '正式断言详情应包含期望“应放过”');
  check(fText.includes('放过 → 命中'), '正式断言详情应包含两侧判定“放过 → 命中”');
  check(fText.includes('退化'), '正式断言详情应标明变化为退化');
  check(fText.includes('计入正确率'), '正式断言详情应标明计入正确率');
  check(fText.includes('两侧结果与命中规则'), '正式断言详情应显示两侧结果区域');
  check(fText.includes('当前策略（基线）') && fText.includes('候选规则'), '正式断言详情应同时展示基线与候选侧');
  check(fText.includes('实际范围') && fText.includes('参与规则') && fText.includes('命中规则'), '正式断言详情应展示侧栏范围和规则信息');
  check(fText.includes('耗时') && fText.includes('Token'), '正式断言详情应展示耗时与 Token');
  check(fText.includes('命中与说明'), '正式断言详情应展示命中与说明');
  check(fText.includes('该样例的全部断言'), '正式断言详情应展示该样例的全部断言');
  sameJson((await formalAssertion.locator('table.rt-mini thead th').allInnerTexts()).map(text => text.trim()), ['规则', '期望', '当前', '候选', '变化', '计分'], '断言详情的小表表头不符');
  check(!fText.includes('严格测试'), '断言详情不应泄漏候选规则全文 marker；候选原文只应出现在顶部差异区');
  const fSides = formalAssertion.locator('.rt-side');
  check((await fSides.count()) === 2, '正式断言详情应有两侧结果');
  check((await fSides.nth(0).innerText()).includes('无命中记录'), '正式基线侧应显示无命中记录');
  check((await fSides.nth(1).locator('.rt-issues li').count()) >= 1 && (await fSides.nth(1).innerText()).includes('AC03'), '正式候选侧应显示 AC03 命中记录');

  const temp3 = res3.locator('section.rt-group[data-group="temporary"]');
  await temp3.waitFor({ state: 'visible' });
  check((await temp3.locator('h4').first().innerText()).trim() === '临时用例（未纳入正式集）', '临时结果组标题应为“临时用例（未纳入正式集）”');
  const tempCount3 = await temp3.locator('.rt-group-count').innerText();
  check(tempCount3.includes('样例 1 条') && tempCount3.includes('断言 1 条') && tempCount3.includes('实际调用 2 次'), '候选临时组计数不符：' + tempCount3);
  sameJson((await temp3.locator('table.rt-stats thead th').allInnerTexts()).map(text => text.trim()), ['指标', '当前策略（基线）', '候选规则'], '候选临时统计表应含当前策略与候选两列');
  expectMetrics(await metricRows(temp3), [
    ['0/1', '1/1'],
    ['0', '0'],
    ['1', '0'],
    ['0', '0'],
    ['0', '0'],
  ]);
  sameJson(await changeChips(temp3), ['退化 0', '改善 1', '其他变化 0', '不变 0', '错误 0', '单侧 0'], '临时样例应恰有一条改善');
  const tempAssertion = temp3.locator('.rt-category[data-change="改善"] .rt-assertion').first();
  check((await temp3.locator('.rt-category[data-change="改善"] .rt-assertion').count()) >= 1, '临时组应有改善断言');
  check((await tempAssertion.locator('.rt-change-pill').innerText()).trim() === '改善', '临时断言变化徽标应为改善');
  const tSummary = await tempAssertion.locator('summary').innerText();
  check(tSummary.includes('改善') && tSummary.includes('临时反例'), '临时改善断言摘要应包含变化与临时名称：' + tSummary);
  check((await tempAssertion.locator('.rt-assert-outcome').innerText()).trim() === '应命中 · 放过 → 命中', '临时改善断言应显示应命中、放过 → 命中');
  await tempAssertion.locator('summary').click();
  await tempAssertion.locator('.rt-detail').waitFor({ state: 'visible' });
  const tText = await tempAssertion.locator('.rt-detail').innerText();
  const tRaw = await tempAssertion.locator('.rt-detail').textContent();
  check(tText.includes('临时用例') && tText.includes('未纳入正式集'), '临时断言详情应标明临时用例未纳入正式集');
  check(tText.includes('不计正式成绩'), '临时断言详情应说明不计正式成绩');
  check(tText.includes('记录分组') && tText.includes('临时用例（未纳入正式集）'), '临时断言详情应显示记录分组为临时用例（未纳入正式集）');
  check(tRaw.includes(tempMarkdown), '临时断言详情应原样展示含换行的临时 Markdown');
  check(tText.includes('# 临时复核') && tText.includes('仅用于本次对比。'), '临时断言详情应展示临时正文两行内容');
  check(tRaw.includes(tempExpectation), '临时断言详情应展示临时人工依据');
  check(tText.includes('应命中'), '临时断言详情应包含期望“应命中”');
  check(tText.includes('放过 → 命中'), '临时断言详情应包含两侧判定“放过 → 命中”');
  check(tText.includes('改善'), '临时断言详情应标明变化为改善');
  check(tText.includes('当前策略（基线）') && tText.includes('候选规则'), '临时断言详情应同时展示基线与候选侧');
  check(tText.includes('测试输入（模拟样例）') && tText.includes('该样例的全部断言'), '临时断言详情应展示输入与全部断言');
  check(!tText.includes('严格测试'), '临时断言详情不应泄漏候选规则全文 marker');

  await btn('返回用例与运行', panel).click();
  await panel.locator('.rt-run-footer').waitFor({ state: 'visible' });
  const evalCountBeforeHistory = evaluateRequests.length;
  await tabHistory().click();
  await until(async () => (await tabHistory().innerText()).includes('评测历史（3）'), '历史标签应显示实际 3 条评测记录，实际：' + (await tabHistory().innerText()));
  const historyNote = panel.locator('p.rt-note').filter({ hasText: '只读回看历史评测' }).first();
  await historyNote.waitFor({ state: 'visible' });
  const historyNoteText = await historyNote.innerText();
  check(historyNoteText.includes('只读回看历史评测') && historyNoteText.includes('不会重新调用模型'), '历史页应说明只读回看且不重新调用模型：' + historyNoteText);
  await until(async () => (await panel.locator('.rt-history-row[data-eval-id]').count()) === 3, '历史列表应恰有 3 行');
  const row1 = panel.locator('.rt-history-row[data-eval-id="' + eval1Id + '"]');
  const row3 = panel.locator('.rt-history-row[data-eval-id="' + eval3Id + '"]');
  await row1.waitFor({ state: 'visible' });
  await row3.waitFor({ state: 'visible' });
  check(await panel.locator('.rt-history-row[data-eval-id="' + eval2Id + '"]').isVisible(), '历史列表应包含第二次基线 EV');
  const row1Text = await row1.innerText();
  check(row1Text.includes(eval1Id + ' · 规则 AC03 · 当前有效'), '首次基线历史标题不符：' + row1Text);
  check(row1Text.includes('实际调用 1 次') && row1Text.includes('策略 v' + policyRev), '首次基线历史元信息不符：' + row1Text);
  check((await row1.locator('.rt-badge').first().innerText()).trim() === '当前有效', '首次基线历史行应显示当前有效徽章');
  await row1.getByRole('button', { name: '查看 ' + eval1Id, exact: true }).click();
  const hist1 = panel.locator('.rt-result[data-evaluation-id="' + eval1Id + '"]');
  await hist1.waitFor({ state: 'visible' });
  const histTitle1 = (await hist1.locator('.rt-result-title').innerText()).trim();
  check(histTitle1.includes(eval1Id) && histTitle1.includes('评测结果') && histTitle1.includes('历史只读'), '历史基线标题应标明历史只读：' + histTitle1);
  const roBanner1 = hist1.locator('.rt-readonly-banner');
  await roBanner1.waitFor({ state: 'visible' });
  const roBanner1Text = await roBanner1.innerText();
  check(roBanner1Text.includes('历史评测 · ' + eval1Id + ' · 只读回看') && roBanner1Text.includes('不会重新调用模型') && roBanner1Text.includes('不提供重跑'), '历史只读横幅说明不符：' + roBanner1Text);
  const metaHist1 = await hist1.locator('.rt-result-meta').innerText();
  check(metaHist1.includes('只读回看') && metaHist1.includes('实际调用 1 次'), '历史基线元信息应含只读回看与实际调用 1 次：' + metaHist1);
  check((await panel.locator('.rt-run-actions').count()) === 0 && (await panel.getByRole('button', { name: '运行评测…', exact: true }).count()) === 0, '历史只读结果不应提供运行操作');
  check((await hist1.locator('.rt-candidate-diff').count()) === 0, '历史基线结果不应有候选差异区');
  const histFormal1 = hist1.locator('section.rt-group[data-group="formal"]');
  await histFormal1.waitFor({ state: 'visible' });
  expectMetrics(await metricRows(histFormal1), [['1/1'], ['0'], ['0'], ['0'], ['0']]);
  check(evaluateRequests.length === evalCountBeforeHistory, '只读查看历史基线不应新增 evaluate 请求');

  await btn('返回评测历史', panel).click();
  await row3.waitFor({ state: 'visible' });
  await row3.getByRole('button', { name: '查看 ' + eval3Id, exact: true }).click();
  const hist3 = panel.locator('.rt-result[data-evaluation-id="' + eval3Id + '"]');
  await hist3.waitFor({ state: 'visible' });
  const histTitle3 = (await hist3.locator('.rt-result-title').innerText()).trim();
  check(histTitle3.includes(eval3Id) && histTitle3.includes('当前策略与候选对比') && histTitle3.includes('历史只读'), '历史候选标题应标明当前策略与候选对比及历史只读：' + histTitle3);
  const roBanner3 = hist3.locator('.rt-readonly-banner');
  await roBanner3.waitFor({ state: 'visible' });
  const roBanner3Text = await roBanner3.innerText();
  check(roBanner3Text.includes('历史评测 · ' + eval3Id + ' · 只读回看') && roBanner3Text.includes('不会重新调用模型') && roBanner3Text.includes('不提供重跑'), '历史候选只读横幅说明不符：' + roBanner3Text);
  check((await panel.locator('.rt-run-actions').count()) === 0 && (await panel.getByRole('button', { name: '运行评测…', exact: true }).count()) === 0, '历史候选结果不应提供运行操作');
  check((await hist3.locator('.rt-candidate-diff').count()) === 1, '历史候选结果应显示候选规则差异区');
  const histFormal3 = hist3.locator('section.rt-group[data-group="formal"]');
  const histTemp3 = hist3.locator('section.rt-group[data-group="temporary"]');
  await histFormal3.waitFor({ state: 'visible' });
  await histTemp3.waitFor({ state: 'visible' });
  const histFormalRows = await metricRows(histFormal3);
  const histTempRows = await metricRows(histTemp3);
  sameJson(histFormalRows[0].values, ['1/1', '0/1'], '历史候选正式组基线/候选正确数不符');
  sameJson(histTempRows[0].values, ['0/1', '1/1'], '历史候选临时组基线/候选正确数不符');
  const staleCandidateWarning = hist3.locator('.rt-warning[role="note"]').filter({ hasText: '此历史评测比较的候选内容与当前已保存规则不同' });
  await staleCandidateWarning.waitFor({ state: 'visible' });
  const staleWarningText = await staleCandidateWarning.innerText();
  check(staleWarningText.includes('旧结果不能为当前草稿、当前规则或新候选背书'), '历史候选与已保存规则不同的警示应说明不能背书：' + staleWarningText);
  const hist3Text = await hist3.innerText();
  check((await hist3.locator('.rt-mismatch').count()) === 0 && !hist3Text.includes('旧评测已失效'), '未保存草稿不改变策略版本，历史候选结果不应被标为失效');
  check(evaluateRequests.length === evalCountBeforeHistory, '只读查看历史候选不应新增 evaluate 请求');

  await btn('返回评测历史', panel).click();
  await row3.waitFor({ state: 'visible' });
  await tabRun().click();
  await panel.locator('.rt-run-footer').waitFor({ state: 'visible' });
  await panel.locator('.rt-draft-note').waitFor({ state: 'visible' });
  check(await candidateCheck().isChecked(), '从历史返回运行页后候选对比选择应保留');
  check((await panel.locator('textarea[aria-label="候选规则文字"]').inputValue()) === draftRule, '从历史返回运行页后候选文字应保留');
  check((await panel.locator('article.rt-temp-card[data-temp-id]').count()) === 1, '从历史返回运行页后临时用例应保留');
  const statusBack = (await panel.locator('.rt-run-status').innerText()).trim();
  check(statusBack.includes('已选择：正式用例 1 条、临时用例 1 条；含候选对比，最多 4 次调用。'), '从历史返回后运行状态应仍为候选+临时 4 次上限：' + statusBack);

  await page.screenshot({path:'tests-desktop.png'});
  await page.setViewportSize({ width: 390, height: 844 });
  await now();
  await panel.locator('.rt-run-footer').waitFor({ state: 'visible' });
  const narrow = await page.evaluate(() => {
    const dialog = document.querySelector('dialog.rule-tests-dialog');
    const body = dialog.querySelector('.rt-body');
    const root = dialog.querySelector('.rt-root');
    const rect = dialog.getBoundingClientRect();
    const rootRect = root.getBoundingClientRect();
    return {
      vw: window.innerWidth,
      docScroll: document.documentElement.scrollWidth,
      left: rect.left,
      right: rect.right,
      width: rect.width,
      rootLeft: rootRect.left,
      rootRight: rootRect.right,
      bodyClient: body.clientWidth,
      bodyScroll: body.scrollWidth,
    };
  });
  check(narrow.vw === 390, '窄屏视口宽度应为 390，实际：' + narrow.vw);
  check(narrow.docScroll <= narrow.vw + 1, '窄屏下文档不应横向溢出，实际 scrollWidth=' + narrow.docScroll);
  check(narrow.left >= -1 && narrow.right <= narrow.vw + 1, '窄屏下测试对话框应位于视口内，实际 left/right=' + narrow.left + '/' + narrow.right);
  check(narrow.width >= 300 && narrow.width <= narrow.vw + 1, '窄屏下测试对话框宽度应合理，实际：' + narrow.width);
  check(narrow.rootLeft >= -1 && narrow.rootRight <= narrow.vw + 1, '窄屏下测试面板根节点不应横向溢出，实际 left/right=' + narrow.rootLeft + '/' + narrow.rootRight);
  check(narrow.bodyScroll <= narrow.bodyClient + 2, '窄屏下面板外层不应横向溢出，实际 scrollWidth/clientWidth=' + narrow.bodyScroll + '/' + narrow.bodyClient);

  const narrowControls = [
    ['测试面板头部', panel.locator('.rt-head').first()],
    ['测试面板标签栏', panel.locator('.rt-tabs').first()],
    ['正式用例卡', caseCard(caseId).first()],
    ['运行操作按钮', panel.locator('.rt-run-actions button').first()],
    ['运行状态说明', panel.locator('.rt-run-status').first()],
  ];
  for (const [name, locator] of narrowControls) {
    await locator.scrollIntoViewIfNeeded();
    check(await locator.isVisible(), '窄屏下' + name + '应可见');
    const box = await locator.boundingBox();
    check(!!box && box.width > 0 && box.height > 0, '窄屏下' + name + '应有非零尺寸');
  }

  await page.screenshot({path:'tests-mobile.png'});
  await page.setViewportSize(originalViewport || { width: 1400, height: 900 });
  await now();
  await panel.locator('.rt-run-footer').waitFor({ state: 'visible' });

  if (await panel.isVisible()) {
    settings = await closeRuleTests(panel);
  } else {
    settings = page.locator('.settings-dialog:visible');
    await settings.waitFor({ state: 'visible' });
  }
  check(await settings.isVisible(), '脚本收尾时设置面板应保持打开');
  ruleInput = settings.locator(ruleSelector);
  await ruleInput.waitFor({ state: 'visible' });
  check((await ruleInput.inputValue()) === draftRule, '整个流程结束后 AC03 仍应保留未保存的草稿');
  check(saveRequests.length === 0, '整个流程不应保存规则或草稿，实际保存请求数：' + saveRequests.length);
  check(errors.length === 0, '页面不应抛出 pageerror：' + errors.join(' / '));

  return { caseId, rev: rev2, evaluations: [eval1Id, eval2Id, eval3Id] };
}
