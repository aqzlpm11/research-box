import { installQuestions } from './ui/questions.js';
import { notice, moveRecord, editRecord, revisions } from './ui/editor.js';
import { installBadge } from './ui/rule-proposals.js';
import { settings, policyBar } from './ui/autocheck.js';
import './ui/audio.js';
import {reading} from './ui/reading.js';
import './ui/charts/index.js';
import { $, labels, actionNames, api, button, bar, dialog, control, choice, refresh, resume } from './ui/controls.js';
const { ids, assetType, field, showList } = rbReader;

function previewSummary(change) {
  return Object.entries(change).map(([key, val]) => {
    const text = Array.isArray(val) ? val.map(value => labels[value] || value).join('、') :
      typeof val === 'boolean' ? (val ? '是' : '否') : key === 'op' ? actionNames[val] : val;
    return (labels[key] || key) + '　' + (text || '—');
  }).join('\n');
}

async function copyText(text, message, panel) {
  try {
    await navigator.clipboard.writeText(text);
    if (panel) panel.error.textContent = message;
    else notice(message);
  } catch {
    const fallback = panel || dialog('复制检查请求 · 尚未执行');
    const input = control(fallback.body, '请手动复制', {type: 'textarea', value: text});
    input.readOnly = true;
    input.select();
  }
}

function checkEnvironment(record) {
  const panel = dialog('检查一次');
  const request = {op: 'check_environment', target: record.id, rev: record.rev};
  const close = button('关闭', () => panel.el.close());
  const again = button('重新检查', () => {
    panel.el.close();
    checkEnvironment(record);
  });
  panel.body.textContent = '正在核对检查范围…';
  panel.actions.append(close);
  panel.el.addEventListener('close', () => panel.body.replaceChildren(), {once:true});
  preview(panel, request, {close, again}).catch(error => {
    panel.body.textContent = error.message;
  });
}

function environmentAction(record, actions) {
  const section = record.sections[0];
  if (record.check_bound) {
    actions.prepend(button('检查一次', () => checkEnvironment(record)));
  } else if (section.guide_rev || section.attachments.some(a => ['script', 'skill'].includes(a.type))) {
    const text = '请读取 Research Box 环境 ' + record.id +
      '，按本次授权核对相关任务和剩余资源，说明范围、时间及不能确认之处。仅检查，不更新记录。此请求本身不授予远程访问权限。';
    actions.prepend(button('复制检查请求', () => copyText(text, '已复制，尚未执行')));
  }
}

async function preview(panel, request, check) {
  panel.error.textContent = '';
  const review = await api('/api/owner/preview', request);
  if (!panel.el.open) return;
  const description = document.createElement('p');
  description.textContent = review.label;
  const impact = document.createElement('p');
  impact.textContent = review.impact;
  const summary = document.createElement('pre');
  summary.textContent = previewSummary(review.change);
  panel.body.replaceChildren(description, impact, ...(Object.keys(review.change).length?[summary]:[]));
  const cancel = button('取消', () => panel.el.close());
  const confirm = button(check ? '确认并检查一次' : '确认', async () => {
    confirm.disabled = true;
    if (check) {
      confirm.textContent = '检查中…';
      panel.actions.replaceChildren(check.close, confirm);
    }
    panel.error.textContent = '';
    try {
      const result = await api('/api/owner/confirm', {token: review.token});
      if (check) {
        if (!panel.el.open) return;
        const text = [review.label, '查询完成时间　' + result.checked_at,
          '检查范围　' + result.scope, '', result.text].join('\n');
        const output = document.createElement('pre');
        output.textContent = text;
        panel.body.replaceChildren(output);
        panel.actions.replaceChildren(check.close, button('复制结果', () =>
          copyText(text, '已复制结果', panel)), check.again);
        return;
      }
      if (result.project || request.op === 'dismiss_samples') {
        rbReader.chooseProject(result.project || null);
        const query = result.project ? '?' + new URLSearchParams({project: result.project}) : '';
        history.replaceState(null, '', '#records' + query);
      }
      panel.el.close();
      await refresh();
    } catch (error) {
      panel.error.textContent = error.message;
      if (check) {
        if (panel.el.open) panel.actions.replaceChildren(check.close, check.again);
      } else confirm.disabled = false;
    }
  }, true);
  panel.actions.hidden = false;
  panel.actions.replaceChildren(cancel, confirm);
  cancel.focus();
}

function formPanel(title, key, getRequest) {
  const panel = dialog(title, key);
  const form = document.createElement('form');
  const actions = bar();
  const proceed = document.createElement('button');
  proceed.className = 'action-button primary-action';
  proceed.textContent = '预览变更';
  actions.append(button('取消', () => panel.el.close()), proceed);
  form.append(actions);
  panel.body.append(form);
  form.addEventListener('submit', async event => {
    event.preventDefault();
    proceed.disabled = true;
    try {
      await preview(panel, getRequest(form));
    } catch (error) {
      panel.error.textContent = error.message;
      proceed.disabled = false;
    }
  });
  return {form, actions};
}

function ownerForm(op, target, rev, fields, preset = {}) {
  const defaults = {target, rev, op, ...preset};
  const key = JSON.stringify([op, target, preset]);
  if (resume(key)) return;
  const {form, actions} = formPanel(actionNames[op], key, form => {
    const request = Object.fromEntries(Object.entries(defaults).filter(([, val]) => val !== undefined));
    for (const [key, val] of new FormData(form)) {
      if (val.trim()) request[key] = val.trim();
    }
    return request;
  });
  for (const [name, options] of fields) control(form, name, options);
  form.append(actions);
}

function projects(host, actions) {
  actions.append(button('新建项目', newProject));
  if (rbReader.starter) {
    const note = document.createElement('div');
    note.className = 'starter-note';
    note.textContent = '当前展示示例数据。';
    note.append(button('清除示例数据', async () => {
      const panel = dialog('清除示例数据');
      panel.actions.append(button('取消', () => panel.el.close()));
      try {
        await preview(panel, {op: 'dismiss_samples'});
      } catch (error) {
        panel.error.textContent = error.message;
      }
    }));
    host.append(note);
  }
}

function newProject() {
  ownerForm('project', undefined, undefined, [['project', {required: true, limit: 50}]]);
}

function startProject(stage) {
  if (rbReader.starter || $('query').value.trim()) return;
  const actions = bar();
  const create = button('新建项目', newProject, !stage);
  const connect = button('连接 Agent', () => settings(), !!stage);
  if (!stage) actions.append(create);
  actions.append(connect);
  if (stage === 'empty') actions.append(create);
  $('detail').querySelector('.empty').append(actions);
}

function experimentButton(record, favorite) {
  const field = favorite ? 'favorite' : 'pinned';
  if (typeof record[field] !== 'boolean') return '';
  const name = favorite ? 'favorite' : 'pin';
  const label = (record[field] ? '取消' : '') + (favorite ? '收藏 ' : '置顶 ') + record.id;
  const icon = favorite ? '<path d="M12 2l3 6.4 7 1-5 5 1.2 7L12 18l-6.2 3.4 1.2-7-5-5 7-1z"/>' :
    '<path transform="rotate(35 12 12)" d="M6 3h12l-2 2v6l3 3v1H5v-1l3-3V5zM12 15v7"/>';
  return '<button type="button" class="'+name+'" data-'+name+'="'+record.id+'" aria-pressed="'+record[field]+
    '" title="'+label+'" aria-label="'+label+'">' +
    '<svg aria-hidden="true" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" ' +
    'stroke-linejoin="round" stroke-linecap="round" stroke-width="1.7">'+icon+'</svg></button>';
}

function experimentButtons(record) {
  return experimentButton(record, true) + experimentButton(record, false);
}

const pendingFlags = new Set();
document.addEventListener('click', async event => {
  const control = event.target.closest('button[data-pin],button[data-favorite]');
  if (!control) return;
  const favorite = control.hasAttribute('data-favorite');
  const name = favorite ? 'favorite' : 'pin';
  const target = control.dataset[name];
  const field = favorite ? 'favorite' : 'pinned';
  const selector = 'button[data-'+name+'="'+target+'"]';
  if (pendingFlags.has(selector)) return;
  pendingFlags.add(selector);
  try {
    const result = await api('/api/owner/'+name, {target, [field]: control.getAttribute('aria-pressed') !== 'true'});
    const record = rbReader.records.find(row => row.id === target);
    if (!record || typeof record[field] !== 'boolean') return;
    record[field] = result[field];
    if (rbReader.page.mode !== 'records' || rbReader.record(target) !== record) return;
    const host = control.closest('#list, #detail');
    const focused = document.activeElement === control;
    showList();
    const detail = $('detail').querySelector(selector);
    if (detail) detail.outerHTML = experimentButton(record, favorite);
    if (focused) (host?.querySelector(selector) || $('favorite-filter'))?.focus({preventScroll:true});
  } catch (error) { notice(error.message); }
  finally { pendingFlags.delete(selector); }
});

function assignAsset(record) {
  const panel = dialog('指定项目 · ' + record.id);
  const note = document.createElement('p');
  note.textContent = '请核对资产后选择项目。保存后不能再移动，旧记录的原文不会改写。';
  panel.body.append(note);
  const project = choice(panel.body, '归属项目', 'project', ['', ...rbReader.projects]);
  const confirm = button('确认归属', async () => {
    if (!project.value) { panel.error.textContent = '请选择项目'; return; }
    confirm.disabled = true;
    try {
      await api('/api/submit', {op: 'edit', target: record.id, rev: record.rev,
        changes: {project: project.value}, request_id: crypto.randomUUID()});
      panel.el.close();
      history.replaceState(null, '', '#records/' + record.id);
      await refresh();
    } catch (error) { panel.error.textContent = error.message; confirm.disabled = false; }
  }, true);
  panel.actions.append(button('取消', () => panel.el.close()), confirm);
}

function archiveAction(record, section, entry) {
  if (!record.project || entry.type === 'skill' || !Number.isInteger(entry.item)) return;
  const host = $(section.key + '-report-' + entry.item);
  if (!host) return;
  const archived = entry.archived === true;
  const label = archived ? '恢复' : '归档';
  const request_id = crypto.randomUUID();
  const action = button(label, async () => {
    if (action.disabled) return;
    action.disabled = true;
    action.textContent = archived ? '正在恢复…' : '正在归档…';
    let submitted = false;
    try {
      const result = await api('/api/submit', {
        op: 'edit', target: section.key, rev: record.rev,
        changes: {attachments: [{item: entry.item, archived: !archived}]},
        request_id,
      });
      submitted = true;
      await refresh();
      if (result.view_status === 'stale') notice('已入账，副本待刷新');
    } catch (error) {
      notice(error.message);
      if (!submitted && action.isConnected) {
        action.disabled = false;
        action.textContent = label;
      } else if (submitted) action.textContent = '已提交，请刷新页面';
    }
  });
  action.dataset.archiveAction = archived ? 'restore' : 'archive';
  action.dataset.item = String(entry.item);
  action.setAttribute('aria-label', label + '材料：' + (entry.name || ''));
  host.querySelector('summary').append(action);
}

function detail(record) {
  if (rbReader.starter) return;
  const correct = target => ownerForm('correct', target, record.rev, [
    ['statement', {required: true, limit: 500}], ['basis', {required: true, limit: 500}],
  ]);
  if (!/^[AE]/.test(record.id)) return;
  const actions = bar();
  $('record-title').after(actions);
  actions.append(button('历史版本', () => revisions(record)));
  if (record.deleted) {
    const kind=record.id.includes('/')?'运行':record.id.startsWith('A')?'资产':'实验';
    actions.prepend(button('恢复'+kind, () => moveRecord(record, 'restore'), true));
    return;
  }
  if (record.id.startsWith('A') && !record.project && rbReader.projects.length) {
    actions.prepend(button('指定项目', () => assignAsset(record), true));
  }
  if(record.id.startsWith('E'))reading.open(record,actions);
  actions.prepend(button('编辑', () => editRecord(record, record.sections[0])));
  actions.insertAdjacentHTML('afterbegin', experimentButtons(record));
  if (record.id.startsWith('A')) {
    actions.append(button('追加更正', () => correct(record.id)));
    if (assetType(record) === '环境') environmentAction(record, actions);
    const editSkill = (skill = {}, item) => ownerForm(item ? 'update_skill' : 'attach_skill',
      record.id, record.rev, [
        ['name', {value: skill.name, required: true, limit: 80}],
        ['location', {value: skill.location, required: true, limit: 1000}],
        ['path', {value: skill.path, limit: 500}],
        ['description', {value: skill.description, limit: 500}],
      ], {item});
    actions.append(button('挂载 Skill', () => editSkill()));
    record.sections[0].attachments.forEach((skill, i) => {
      if (skill.type !== 'skill') return;
      const item = skill.item ?? i + 1;
      const controls = bar();
      controls.append(button('修改 Skill', () => editSkill(skill, item)),
        button('撤下 Skill', () => ownerForm('withdraw_skill', record.id, record.rev, [], {item})));
      $(record.id + '-report-' + item).append(controls);
    });
    if (['代码', '环境'].includes(field(record, '类型'))) {
      const section = record.sections[0];
      const current = section.guides?.find(g => g.rev === section.guide_rev);
      actions.prepend(button(current ? '修订说明' : '发布说明', () => ownerForm('guide', record.id, record.rev, [
        ['applies', {value: current?.applies, required: true, limit: 500}],
        ['verify', {value: current?.verify, required: true, limit: 500}],
        ['text', {value: current?.text, type: 'textarea', limit: 4000}],
        ['source', {value: current?.source, limit: 500}],
      ])));
      if (current) actions.append(button('撤下说明', () => ownerForm('withdraw_guide', record.id, record.rev,
        [['reason', {required: true, limit: 500}]])));
    }
    if (record.project) {
      const bottom = bar();
      bottom.append(button('移入回收站', () => moveRecord(record, 'delete')));
      $('detail').append(bottom);
    }
  } else if (record.id.startsWith('E')) {
    for (const section of record.sections) {
      for (const entry of section.attachments || []) {
        if (!entry.saved || entry.file) continue;
        const host = $(section.key + '-report-' + entry.item);
        const controls = bar();
        controls.append(button('编辑报告', () => editRecord(record, section, false, entry)),
          button('报告历史', () => revisions(record, section.key, entry.item)));
        host.querySelector('summary').after(controls);
      }
    }
    actions.append(button('补录运行', () => editRecord(record, record.sections[0], true)),
      button('移入回收站', () => moveRecord(record, 'delete')));
    for (const section of record.sections.slice(1)) {
      $(section.key).querySelector('.flex').append(button('编辑', () => editRecord(record, section)),
        button('历史版本', () => revisions(record, section.key)),
        button('追加更正', () => correct(section.key)),
        button('移入回收站', () => moveRecord(record, 'delete', record.rev, section.key)));
    }
  }
  for (const section of record.sections) {
    for (const entry of section.attachments || []) archiveAction(record, section, entry);
  }
}

function copySuggestion(item) {
  const refs = [...new Set([...item.example.matchAll(ids)].map(match => match[1]))];
  const text = [
    '请核对 Research Box 工具改进建议 ' + item.id + '。',
    refs.length ? '相关记录　' + refs.join('、') : '',
    '问题　' + item.problem, '实例　' + item.example, '建议　' + item.proposal,
    '请复现工具问题，核对适用范围，再提出可验证的改法。',
  ].filter(Boolean).join('\n');
  navigator.clipboard.writeText(text).catch(() => {
    const panel = dialog('复制给 Agent');
    const input = control(panel.body, '内容', {type: 'textarea', value: text});
    panel.actions.append(button('关闭', () => panel.el.close()));
    input.select();
  });
}

function inbox() {
  policyBar();
  for (const item of rbReader.suggestions) {
    const host = document.querySelector('[data-suggestion="' + item.id + '"]');
    if (!host) continue;
    const actions = bar();
    if (['待审', '暂缓'].includes(item.decision)) {
      for (const decision of ['采纳', '暂缓', '不采纳']) {
        actions.append(button(decision, () => ownerForm('decide', item.id, item.rev,
          [['reason', {limit: 500}]], {decision})));
      }
    }
    actions.append(button('复制给 Agent', () => copySuggestion(item)));
    host.append(actions);
  }
}

$('stamp').textContent = '本机服务';
const brand = document.querySelector('.brand');
const trigger = button('', () => settings());
trigger.className = brand.className;
trigger.title = '设置';
trigger.setAttribute('aria-label', 'Research Box 设置');
trigger.append(...brand.childNodes);
brand.replaceWith(trigger);
installBadge(trigger,()=>settings(2,null,true));
const assetAt = params => api('/api/asset?'+new URLSearchParams(params));
rbReader.mount({ reading, assetAt, projects, detail, inbox, startProject, experimentButtons, questions:installQuestions() });
