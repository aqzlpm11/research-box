import { api, button, dialog } from './controls.js';

const OP_LABELS = {
  experiment: '新建实验',
  run: '新建运行',
  asset: '资产',
  edit: '编辑已有记录',
  update: '更新运行',
  report: '报告',
};
const OP_PLACEHOLDERS = {
  experiment: '新建实验可留空',
  run: '父实验编号，如 E001',
  asset: '新建资产可留空',
  edit: '如 E001 或 E001/R1',
  update: '如 E001/R1',
  report: '如 E001',
};
const EXPECT_VALUES = ['allow', 'reject', 'not_applicable'];
const EXPECT_LABELS = { allow: '应放过', reject: '应命中', not_applicable: '应不适用' };
const OUTCOME_LABELS = { reject: '命中', allow: '放过', not_applicable: '不适用', error: '执行错误', unavailable: '不可评' };
const CHANGE_ORDER = ['退化', '改善', '其他变化', '不变', '错误', '单侧'];
const CHANGE_CLASS = { '退化': 'regress', '改善': 'improve', '其他变化': 'other', '不变': 'same', '错误': 'error', '单侧': 'single' };
const PENDING = '待审';

const TEXT_FIELDS = [
  { key: 'markdown', label: 'Markdown 正文', multiline: true },
  { key: 'title', label: '标题', multiline: false },
  { key: 'body', label: '报告正文', multiline: true },
  { key: 'state', label: '状态', multiline: false },
  { key: 'purpose', label: '目的', multiline: true },
  { key: 'method', label: '方法', multiline: true },
  { key: 'result', label: '结果', multiline: true },
  { key: 'handoff', label: '交接', multiline: true },
  { key: 'kind', label: '类型', multiline: false },
  { key: 'version', label: '版本', multiline: false },
  { key: 'summary', label: '摘要', multiline: true },
];
const TEXT_FIELD_MAP = new Map(TEXT_FIELDS.map(field => [field.key, field]));
const BAG_KEYS = TEXT_FIELDS.map(field => field.key).concat(['inputs', 'media']);

function el(tag, props) {
  const node = document.createElement(tag);
  if (props) {
    for (const key of Object.keys(props)) {
      const value = props[key];
      if (value === null || value === undefined || value === false) continue;
      if (key === 'class') node.className = value;
      else if (key === 'text') node.textContent = String(value);
      else if (key === 'dataset') Object.assign(node.dataset, value);
      else if (key.indexOf('on') === 0 && typeof value === 'function') node.addEventListener(key.slice(2).toLowerCase(), value);
      else if (key === 'value') node.value = value;
      else if (key === 'checked' || key === 'disabled' || key === 'hidden' || key === 'open' || key === 'selected') node[key] = !!value;
      else if (value === true) node.setAttribute(key, '');
      else node.setAttribute(key, String(value));
    }
  }
  for (let i = 2; i < arguments.length; i++) append(node, arguments[i]);
  return node;
}

function append(node, child) {
  if (Array.isArray(child)) {
    for (const item of child) append(node, item);
    return;
  }
  if (child === null || child === undefined || child === false) return;
  node.append(child instanceof Node ? child : document.createTextNode(String(child)));
}

function actionButton(text, handler, cls) {
  const node = button(text, handler);
  if (cls) node.classList.add.apply(node.classList, cls.split(' '));
  return node;
}

function newRequestId(prefix) {
  const random = globalThis.crypto && typeof globalThis.crypto.randomUUID === 'function'
    ? globalThis.crypto.randomUUID()
    : Date.now().toString(36) + '-' + Math.random().toString(36).slice(2, 12);
  return (prefix || 'rt') + '-' + random;
}

function deepClone(value) {
  return value === null || value === undefined ? value : JSON.parse(JSON.stringify(value));
}

function stable(value) {
  if (Array.isArray(value)) return '[' + value.map(stable).join(',') + ']';
  if (value && typeof value === 'object') {
    return '{' + Object.keys(value).sort().map(key => JSON.stringify(key) + ':' + stable(value[key])).join(',') + '}';
  }
  return JSON.stringify(value);
}

function truncate(value, limit) {
  const text = String(value === null || value === undefined ? '' : value).replace(/\s+/g, ' ').trim();
  return text.length > limit ? text.slice(0, limit - 1) + '…' : text;
}

function errorCode(error) {
  return String(error && error.response && error.response.error && error.response.error.code || '');
}

function isConflictError(error) {
  return /CONFLICT|STALE|OUTDATED/i.test(errorCode(error));
}

function formatTime(at) {
  if (!at) return '时间未知';
  const date = new Date(at);
  if (Number.isNaN(date.getTime())) return String(at);
  const pad = number => String(number).padStart(2, '0');
  return date.getFullYear() + '-' + pad(date.getMonth() + 1) + '-' + pad(date.getDate()) + ' ' +
    pad(date.getHours()) + ':' + pad(date.getMinutes()) + ':' + pad(date.getSeconds());
}

function outcomeLabel(value) {
  if (value === null || value === undefined || value === '') return '未运行';
  return OUTCOME_LABELS[value] || String(value);
}

function formatUsage(usage) {
  if (!usage || typeof usage !== 'object') return '未知';
  const shown = value => typeof value === 'number' && Number.isFinite(value) ? String(value) : '未知';
  return '提示 ' + shown(usage.prompt_tokens) + ' · 补全 ' + shown(usage.completion_tokens) +
    ' · 总计 ' + shown(usage.total_tokens);
}

function ratioText(stats) {
  const total = Number(stats && stats.total) || 0;
  const correct = Number(stats && stats.correct) || 0;
  if (total <= 0) return '0/0（无可计分断言）';
  return correct + '/' + total;
}

function expectText(expect) {
  const keys = Object.keys(expect || {});
  if (!keys.length) return '未设置期望';
  return keys.map(id => id + '：' + (EXPECT_LABELS[expect[id]] || String(expect[id]))).join('；');
}

function formatBag(bag) {
  const lines = [];
  for (const key of Object.keys(bag || {})) {
    const value = bag[key];
    if (key === 'inputs' && Array.isArray(value)) {
      if (!value.length) lines.push('  输入清单：（空）');
      else {
        lines.push('  输入清单：');
        value.forEach((item, index) => {
          const extra = [];
          if (item && item.ref) extra.push('编号 ' + item.ref);
          if (item && item.detail) extra.push('说明 ' + item.detail);
          lines.push('    ' + (index + 1) + '. 角色：' + (item && item.role || '（空）') + (extra.length ? '；' + extra.join('；') : ''));
        });
      }
    } else if (key === 'media' && Array.isArray(value)) {
      if (!value.length) lines.push('  随文材料：（空）');
      else {
        lines.push('  随文材料：');
        value.forEach((item, index) => {
          if (!item) return;
          let description = item.type === 'image' ? '图片' : '音频';
          if (item.type === 'audio') description += item.player ? '（有播放入口，同源编号 ' + (item.source === undefined ? '未填' : item.source) + '）' : '（无播放入口）';
          lines.push('    ' + (index + 1) + '. ' + (item.path || '（未命名）') + ' · ' + description);
        });
      }
    } else if (TEXT_FIELD_MAP.has(key)) {
      const field = TEXT_FIELD_MAP.get(key);
      const raw = value === null || value === undefined ? '' : String(value);
      if (field.multiline) lines.push('  ' + field.label + '：\n    ' + raw);
      else lines.push('  ' + field.label + '：' + raw);
    } else {
      lines.push('  ' + key + '：' + String(value));
    }
  }
  return lines.length ? lines.join('\n') : '（未提供）';
}

function formatSample(sample) {
  if (!sample || typeof sample !== 'object') return '（没有样例）';
  const lines = [];
  lines.push('动作：' + (OP_LABELS[sample.op] || sample.op || '未指定'));
  lines.push('目标：' + (sample.target || '未指定（新建可留空）'));
  if (sample.before && Object.keys(sample.before).length) lines.push('变更前：\n' + formatBag(sample.before));
  else lines.push('变更前：未提供');
  lines.push('变更内容：\n' + formatBag(sample.changes));
  if (sample.assets && typeof sample.assets === 'object' && Object.keys(sample.assets).length) {
    lines.push('样例内资产背景：');
    for (const id of Object.keys(sample.assets)) {
      const asset = sample.assets[id] || {};
      lines.push('  ' + id + ' · ' + (asset.title || '（无标题）') + ' · ' + (asset.kind || '（无类型）') +
        (asset.version ? ' · 版本 ' + asset.version : ''));
    }
  }
  return lines.join('\n');
}

function orderedBagKeys(bag) {
  return BAG_KEYS.filter(key => Object.prototype.hasOwnProperty.call(bag || {}, key));
}

function bagHasContent(bag) {
  for (const key of orderedBagKeys(bag)) {
    const value = bag[key];
    if (key === 'inputs' || key === 'media') {
      if (Array.isArray(value) && value.length) return true;
    } else if (String(value === null || value === undefined ? '' : value).trim() !== '') return true;
  }
  return false;
}

function defaultSample() {
  return { op: 'experiment', changes: { markdown: '' } };
}

function createSampleEditor(initialSample) {
  const sample = initialSample && typeof initialSample === 'object' ? deepClone(initialSample) : null;
  const model = {
    op: sample && OP_LABELS[sample.op] ? sample.op : 'experiment',
    target: sample && typeof sample.target === 'string' ? sample.target : '',
    before: sample && sample.before && typeof sample.before === 'object' ? deepClone(sample.before) : {},
    changes: sample && sample.changes && typeof sample.changes === 'object' ? deepClone(sample.changes) : { markdown: '' },
    assetRows: [],
  };
  if (sample && sample.assets && typeof sample.assets === 'object') {
    for (const id of Object.keys(sample.assets)) {
      const asset = sample.assets[id] || {};
      model.assetRows.push({ id: id, title: asset.title || '', kind: asset.kind || '', version: asset.version || '' });
    }
  }
  const root = el('div', { class: 'rt-sample-editor' });

  function labeledField(text, input, grow) {
    return el('label', { class: 'rt-inline-field' + (grow ? ' rt-grow' : '') }, el('span', { text: text }), input);
  }

  function renderInputs(bag, bagKey, bagLabel) {
    const list = bag.inputs;
    const box = el('div', { class: 'rt-array rt-inputs-editor' });
    box.append(el('p', { class: 'rt-note', text: '每行填写角色（必填）、编号（可选）和说明（可选）。' }));
    if (!Array.isArray(list)) bag.inputs = [];
    const rows = Array.isArray(bag.inputs) ? bag.inputs : [];
    rows.forEach((item, index) => {
      if (!item || typeof item !== 'object') item = rows[index] = { role: '', ref: '', detail: '' };
      const role = el('input', { type: 'text', value: item.role || '', placeholder: '如 环境、模型、样本', 'aria-label': bagLabel + ' · 输入 ' + (index + 1) + ' · 角色' });
      role.oninput = () => { item.role = role.value; };
      const ref = el('input', { type: 'text', value: item.ref || '', placeholder: '如 A001（可选）', 'aria-label': bagLabel + ' · 输入 ' + (index + 1) + ' · 编号（可选）' });
      ref.oninput = () => { item.ref = ref.value; };
      const detail = el('input', { type: 'text', value: item.detail || '', placeholder: '可选说明', 'aria-label': bagLabel + ' · 输入 ' + (index + 1) + ' · 说明（可选）' });
      detail.oninput = () => { item.detail = detail.value; };
      const remove = actionButton('移除', () => { rows.splice(index, 1); render(); }, 'rt-link rt-small-btn');
      box.append(el('div', { class: 'rt-array-row rt-inputs-row' },
        labeledField('角色', role, false), labeledField('编号（可选）', ref, false), labeledField('说明（可选）', detail, true), remove));
    });
    const add = actionButton('添加输入', () => { rows.push({ role: '', ref: '', detail: '' }); render(); });
    box.append(el('div', { class: 'rt-add-row' }, add));
    return box;
  }

  function renderMedia(bag, bagKey, bagLabel) {
    if (!Array.isArray(bag.media)) bag.media = [];
    const rows = Array.isArray(bag.media) ? bag.media : [];
    const box = el('div', { class: 'rt-array rt-media-editor' });
    box.append(el('p', { class: 'rt-note', text: '只需填写样例内相对名，例如 audio/440.wav 或 figs/demo.png；不会读取真实文件或播放音频。' }));
    rows.forEach((item, index) => {
      if (!item || typeof item !== 'object') item = rows[index] = { path: '', type: 'image' };
      if (item.type !== 'audio') item.type = 'image';
      const path = el('input', { type: 'text', value: item.path || '', placeholder: '样例内相对名', 'aria-label': bagLabel + ' · 媒体 ' + (index + 1) + ' · 相对名' });
      path.oninput = () => { item.path = path.value; };
      const type = el('select', { 'aria-label': bagLabel + ' · 媒体 ' + (index + 1) + ' · 类型' });
      type.add(new Option('图片', 'image'));
      type.add(new Option('音频', 'audio'));
      type.value = item.type;
      type.onchange = () => {
        item.type = type.value;
        if (item.type === 'image') { delete item.player; delete item.source; }
        else { item.player = item.player === true; if (!item.player) delete item.source; }
        render();
      };
      const fields = [labeledField('样例内相对名', path, true), labeledField('类型', type, false)];
      if (item.type === 'audio') {
        const player = el('input', { type: 'checkbox', checked: item.player === true, 'aria-label': bagLabel + ' · 媒体 ' + (index + 1) + ' · 有播放入口' });
        player.onchange = () => {
          item.type = 'audio';
          item.player = player.checked;
          if (player.checked) { if (!Number.isInteger(Number(item.source)) || Number(item.source) < 1) item.source = 1; }
          else delete item.source;
          render();
        };
        fields.push(el('label', { class: 'rt-inline-check' }, player, '有播放入口'));
        if (item.player === true) {
          const source = el('input', { type: 'number', min: '1', step: '1', value: item.source === undefined ? 1 : item.source, 'aria-label': bagLabel + ' · 媒体 ' + (index + 1) + ' · 同源编号' });
          source.oninput = () => { item.source = source.value; };
          fields.push(labeledField('同源编号', source, false));
        }
      }
      const remove = actionButton('移除', () => { rows.splice(index, 1); render(); }, 'rt-link rt-small-btn');
      box.append(el('div', { class: 'rt-array-row rt-media-row' }, fields, remove));
    });
    const add = actionButton('添加媒体', () => { rows.push({ path: '', type: 'image' }); render(); });
    box.append(el('div', { class: 'rt-add-row' }, add));
    return box;
  }

  function renderBag(bag, bagKey, title, hint) {
    const section = el('section', { class: 'rt-bag', dataset: { bag: bagKey } });
    section.append(el('div', { class: 'rt-bag-head' }, el('h4', { text: title }), el('span', { class: 'rt-muted rt-small', text: hint })));
    const keys = orderedBagKeys(bag);
    if (!keys.length) section.append(el('p', { class: 'rt-empty rt-small', text: '未填写字段' }));
    for (const key of keys) {
      if (key === 'inputs') {
        const head = el('div', { class: 'rt-field-head' }, el('span', { class: 'rt-field-title', text: '输入清单' }),
          actionButton('移除此字段', () => { delete bag[key]; render(); }, 'rt-link rt-small-btn'));
        section.append(el('div', { class: 'rt-field-row', dataset: { field: key } }, head, renderInputs(bag, bagKey, title)));
      } else if (key === 'media') {
        const head = el('div', { class: 'rt-field-head' }, el('span', { class: 'rt-field-title', text: '随文材料（音频/图片）' }),
          actionButton('移除此字段', () => { delete bag[key]; render(); }, 'rt-link rt-small-btn'));
        section.append(el('div', { class: 'rt-field-row', dataset: { field: key } }, head, renderMedia(bag, bagKey, title)));
      } else {
        const field = TEXT_FIELD_MAP.get(key);
        if (!field) continue;
        const raw = bag[key];
        let input;
        if (field.multiline) {
          input = el('textarea', { rows: '3', 'aria-label': title + ' · ' + field.label, placeholder: '填写' + field.label });
          input.value = raw === null || raw === undefined ? '' : String(raw);
        } else {
          input = el('input', { type: 'text', value: raw === null || raw === undefined ? '' : String(raw), 'aria-label': title + ' · ' + field.label, placeholder: '填写' + field.label });
        }
        input.oninput = () => { bag[key] = input.value; };
        const head = el('div', { class: 'rt-field-head' }, el('span', { class: 'rt-field-title', text: field.label }),
          actionButton('移除此字段', () => { delete bag[key]; render(); }, 'rt-link rt-small-btn'));
        section.append(el('div', { class: 'rt-field-row', dataset: { field: key } }, head, input));
      }
    }
    const remaining = BAG_KEYS.filter(key => !Object.prototype.hasOwnProperty.call(bag, key));
    const add = el('select', { class: 'rt-add-field', 'aria-label': title + ' · 添加字段' });
    add.add(new Option('添加字段…', ''));
    for (const key of remaining) {
      let label = key;
      if (key === 'inputs') label = '输入清单';
      else if (key === 'media') label = '随文材料（音频/图片）';
      else if (TEXT_FIELD_MAP.has(key)) label = TEXT_FIELD_MAP.get(key).label;
      add.add(new Option(label, key));
    }
    add.onchange = () => {
      const key = add.value;
      if (!key) return;
      bag[key] = key === 'inputs' || key === 'media' ? [] : '';
      render();
    };
    section.append(el('div', { class: 'rt-add-row' }, add));
    return section;
  }

  function renderAssets() {
    const section = el('section', { class: 'rt-bag' });
    section.append(el('div', { class: 'rt-bag-head' }, el('h4', { text: '样例内资产背景（可选）' }),
      el('span', { class: 'rt-muted rt-small', text: '仅作为样例背景，不代表库中真实资产。' })));
    if (!model.assetRows.length) section.append(el('p', { class: 'rt-empty rt-small', text: '未提供资产背景' }));
    model.assetRows.forEach((asset, index) => {
      const id = el('input', { type: 'text', value: asset.id || '', placeholder: '如 A001', 'aria-label': '样例内资产 ' + (index + 1) + ' · 资产编号' });
      id.oninput = () => { asset.id = id.value; };
      const title = el('input', { type: 'text', value: asset.title || '', 'aria-label': '样例内资产 ' + (index + 1) + ' · 标题' });
      title.oninput = () => { asset.title = title.value; };
      const kind = el('input', { type: 'text', value: asset.kind || '', placeholder: '如 环境、数据集', 'aria-label': '样例内资产 ' + (index + 1) + ' · 类型' });
      kind.oninput = () => { asset.kind = kind.value; };
      const version = el('input', { type: 'text', value: asset.version || '', 'aria-label': '样例内资产 ' + (index + 1) + ' · 版本（可选）' });
      version.oninput = () => { asset.version = version.value; };
      const remove = actionButton('移除', () => { model.assetRows.splice(index, 1); render(); }, 'rt-link rt-small-btn');
      section.append(el('div', { class: 'rt-array-row rt-assets-row' },
        labeledField('资产编号', id, false), labeledField('标题', title, true), labeledField('类型', kind, false),
        labeledField('版本（可选）', version, false), remove));
    });
    section.append(el('div', { class: 'rt-add-row' }, actionButton('添加样例资产', () => { model.assetRows.push({ id: '', title: '', kind: '', version: '' }); render(); })));
    return section;
  }

  function render() {
    const previousTargetFocus = document.activeElement && document.activeElement.getAttribute && document.activeElement.getAttribute('aria-label') === '样例目标';
    root.replaceChildren();
    const op = el('select', { 'aria-label': '样例动作' });
    for (const key of Object.keys(OP_LABELS)) op.add(new Option(OP_LABELS[key], key));
    op.value = model.op;
    op.onchange = () => { model.op = op.value; render(); };
    const target = el('input', { type: 'text', value: model.target, placeholder: OP_PLACEHOLDERS[model.op] || '', 'aria-label': '样例目标' });
    target.oninput = () => { model.target = target.value; };
    root.append(el('div', { class: 'rt-sample-top' },
      labeledField('样例动作', op, false),
      labeledField('样例目标（可选）', target, true)));
    root.append(el('p', { class: 'rt-note', text: '以下均为独立模拟样例，只用于送审，不会读取本机真实文件、路径或凭据。' }));
    root.append(renderBag(model.before, 'before', '变更前材料（可选）', '可留空；填写被修改前的已知内容。'));
    root.append(renderBag(model.changes, 'changes', '变更内容', '至少填写一项；编辑只写发生变化的内容。'));
    root.append(renderAssets());
    if (previousTargetFocus) target.focus();
  }

  function readBag(bag, label) {
    const result = {};
    for (const key of orderedBagKeys(bag)) {
      const value = bag[key];
      if (key === 'inputs') {
        if (!Array.isArray(value) || !value.length) throw new Error(label + '：请至少添加一行输入，或移除“输入清单”字段。');
        result.inputs = value.map((item, index) => {
          const role = String(item && item.role || '').trim();
          if (!role) throw new Error(label + '：第 ' + (index + 1) + ' 个输入缺少角色。');
          const input = { role: role };
          const ref = String(item && item.ref || '').trim();
          const detail = String(item && item.detail || '').trim();
          if (ref) input.ref = ref;
          if (detail) input.detail = detail;
          return input;
        });
      } else if (key === 'media') {
        if (!Array.isArray(value) || !value.length) throw new Error(label + '：请至少添加一项随文材料，或移除“随文材料”字段。');
        result.media = value.map((item, index) => {
          const path = String(item && item.path || '').trim();
          if (!path) throw new Error(label + '：第 ' + (index + 1) + ' 个媒体缺少样例内相对名。');
          if (item && item.type === 'image') return { path: path, type: 'image' };
          const player = !!(item && item.player === true);
          const media = { path: path, type: 'audio', player: player };
          if (player) {
            const source = Number(item && item.source);
            if (!Number.isInteger(source) || source < 1) throw new Error(label + '：第 ' + (index + 1) + ' 个音频的同源编号应为正整数。');
            media.source = source;
          }
          return media;
        });
      } else if (TEXT_FIELD_MAP.has(key)) {
        result[key] = value === null || value === undefined ? '' : String(value);
      }
    }
    return result;
  }

  function read() {
    const output = { op: model.op };
    const target = String(model.target || '').trim();
    if (target) output.target = target;
    const before = readBag(model.before, '变更前材料');
    if (Object.keys(before).length && bagHasContent(before)) output.before = before;
    const changes = readBag(model.changes, '变更内容');
    if (!Object.keys(changes).length) throw new Error('请至少为“变更内容”添加一个字段。');
    if (!bagHasContent(changes)) throw new Error('“变更内容”不能全部为空，请填写至少一项。');
    output.changes = changes;
    const assets = {};
    const seen = new Set();
    model.assetRows.forEach((asset, index) => {
      const id = String(asset.id || '').trim();
      const title = String(asset.title || '').trim();
      const kind = String(asset.kind || '').trim();
      const version = String(asset.version || '').trim();
      if (!id) throw new Error('第 ' + (index + 1) + ' 个样例资产缺少资产编号。');
      if (seen.has(id)) throw new Error('样例资产编号重复：' + id + '。');
      seen.add(id);
      if (!title) throw new Error('样例资产 ' + id + ' 缺少标题。');
      if (!kind) throw new Error('样例资产 ' + id + ' 缺少类型。');
      const item = { title: title, kind: kind };
      if (version) item.version = version;
      assets[id] = item;
    });
    if (Object.keys(assets).length) output.assets = assets;
    return output;
  }

  render();
  return { el: root, read: read };
}

function expectDefs(initialExpect, rules, newRuleOnly) {
  const defs = [];
  const seen = new Set();
  if (newRuleOnly) {
    defs.push({ id: 'NEW', text: '新规则（试跑，不保存）', available: true });
    seen.add('NEW');
    for (const id of Object.keys(initialExpect || {})) {
      if (!seen.has(id)) { defs.push({ id: id, text: '', available: false }); seen.add(id); }
    }
    return defs;
  }
  for (const rule of rules || []) {
    if (!rule || !rule.id || seen.has(rule.id)) continue;
    defs.push({ id: rule.id, text: rule.text || '', available: true });
    seen.add(rule.id);
  }
  for (const id of Object.keys(initialExpect || {})) {
    if (!seen.has(id)) { defs.push({ id: id, text: '', available: false }); seen.add(id); }
  }
  return defs;
}

function createCaseForm(initialCase, options) {
  const initial = deepClone(initialCase || { name: '', sample: null, expect: {}, basis: '' });
  if (!initial.expect || typeof initial.expect !== 'object') initial.expect = {};
  const defs = expectDefs(initial.expect, options.rules || [], !!options.newRuleOnly);
  const form = el('div', { class: 'rt-case-form' });
  const error = el('p', { class: 'rt-form-error', role: 'alert' });
  const nameInput = el('input', { type: 'text', name: 'case-name', maxlength: '200', value: initial.name || '', 'aria-label': '用例名称', placeholder: '简短说明这条用例要检验什么' });
  form.append(el('label', { class: 'owner-field' }, '用例名称', nameInput));

  const sampleEditor = createSampleEditor(initial.sample && typeof initial.sample === 'object' ? initial.sample : null);
  const previewBox = el('div', { class: 'rt-preview', hidden: true, role: 'status' });
  let previewSequence = 0;
  const previewButton = actionButton('预览送审样例', async () => {
    const sequence = ++previewSequence;
    previewBox.hidden = false;
    previewBox.className = 'rt-preview';
    previewBox.textContent = '正在生成模拟预览…';
    previewButton.disabled = true;
    try {
      const sample = sampleEditor.read();
      const response = await api('/api/owner/autocheck/tests/preview', { sample: sample });
      if (sequence !== previewSequence) return;
      previewBox.replaceChildren();
      previewBox.append(el('strong', { text: '模拟预览 · 送审样例（不代表读取了真实文件或播放了音频）' }));
      const list = el('dl', { class: 'rt-kv' });
      list.append(el('dt', { text: '送审样例' }), el('dd', { text: response && response.context !== undefined ? String(response.context) : '（未返回）' }));
      list.append(el('dt', { text: '实际范围' }), el('dd', { text: response && Array.isArray(response.scopes) ? (response.scopes.join('、') || '无') : '（未返回）' }));
      list.append(el('dt', { text: '参与规则' }), el('dd', { text: response && Array.isArray(response.applied) ? (response.applied.join('、') || '无') : '（未返回）' }));
      previewBox.append(list);
    } catch (failure) {
      if (sequence !== previewSequence) return;
      previewBox.className = 'rt-preview rt-preview-error';
      previewBox.textContent = '预览失败：' + (failure && failure.message || '请求未完成');
    } finally {
      if (sequence === previewSequence) previewButton.disabled = false;
    }
  });
  const previewActions = el('div', { class: 'action-bar rt-preview-actions' }, previewButton);
  const sampleBox = el('div', { class: 'rt-sample-box' },
    el('div', { class: 'rt-field-head' }, el('span', { class: 'rt-field-title', text: '模拟样例（必填）' }),
      el('span', { class: 'rt-muted rt-small', text: '仅限虚构或脱敏、可交给审查模型阅读的材料' })));
  sampleBox.append(sampleEditor.el, previewActions, previewBox);
  form.append(sampleBox);

  const expects = el('fieldset', { class: 'rt-expects' });
  expects.append(el('legend', { text: '期望（至少一项）' }));
  if (!defs.length) expects.append(el('p', { class: 'rt-warning', text: '当前没有可用规则，无法设置期望；请先在策略中启用规则。' }));
  const expectRows = [];
  defs.forEach(def => {
    let label = def.id;
    if (def.id === 'NEW') label += ' · 新规则（试跑，不保存）';
    else if (def.available) label += ' · ' + (truncate(def.text, 42) || '（无规则文字）');
    else label += ' · 不可评（当前规则不存在、已停用或不可见）';
    const select = el('select', { 'aria-label': '期望 · ' + def.id });
    select.add(new Option('不列入期望', ''));
    for (const value of EXPECT_VALUES) select.add(new Option(EXPECT_LABELS[value], value));
    const initialValue = Object.prototype.hasOwnProperty.call(initial.expect, def.id) && EXPECT_VALUES.includes(initial.expect[def.id]) ? initial.expect[def.id] : '';
    select.value = initialValue;
    expectRows.push({ id: def.id, select: select, available: def.available });
    expects.append(el('div', { class: 'rt-expect-row' },
      el('span', { class: 'rt-expect-rule', text: label }),
      def.available ? null : el('span', { class: 'rt-badge rt-badge-warn', text: '不可评' }),
      select));
  });
  form.append(expects);
  if (options.newRuleOnly) form.append(el('p', { class: 'rt-note', text: '新规则没有旧基线，只能试跑临时用例；结果只展示试跑，不计算改善或退化。' }));

  const basisInput = el('textarea', { name: 'case-basis', rows: '3', 'aria-label': '人工依据', placeholder: '说明为什么这样判断，例如：只改运行输入，不应要求修改实验标题。' });
  basisInput.value = initial.basis || '';
  form.append(el('label', { class: 'owner-field' }, '人工依据', basisInput));
  form.append(error);

  function showError(message, focusNode) {
    error.textContent = message || '';
    if (message) {
      if (error.scrollIntoView) error.scrollIntoView({ block: 'nearest' });
      if (focusNode && focusNode.focus) focusNode.focus();
    }
  }

  function read() {
    showError('');
    const name = nameInput.value.trim();
    if (!name) { showError('请填写用例名称。', nameInput); throw new Error('请填写用例名称。'); }
    let sample;
    try { sample = sampleEditor.read(); }
    catch (failure) { showError(failure.message); throw failure; }
    const expect = {};
    for (const row of expectRows) {
      if (row.select.value) expect[row.id] = row.select.value;
    }
    if (!Object.keys(expect).length) { showError('请至少为一条规则选择期望。'); throw new Error('请至少为一条规则选择期望。'); }
    const basis = basisInput.value.trim();
    if (!basis) { showError('请填写人工依据。', basisInput); throw new Error('请填写人工依据。'); }
    return { name: name, sample: sample, expect: expect, basis: basis };
  }

  return { el: form, read: read, showError: showError, prepend: function (node) { form.prepend(node); }, focus: function () { nameInput.focus(); }, setErrorParagraph: function () { return error; } };
}

function expectationInitial(defaultRuleId, existing) {
  if (existing && typeof existing === 'object' && Object.keys(existing).length) return deepClone(existing);
  if (defaultRuleId === 'NEW') return { NEW: 'allow' };
  if (defaultRuleId) { const expect = {}; expect[defaultRuleId] = 'allow'; return expect; }
  return {};
}

export async function loadTestSummary() {
  return api('/api/owner/autocheck/tests/read', {});
}

export function createRuleTestEntry(ruleId, open) {
  const root = el('div', { class: 'rule-tests-entry' });
  const trigger = actionButton('测试用例', open, 'rule-test-button');
  trigger.dataset.rule = ruleId;
  const status = el('span', { class: 'rule-test-status', role: 'status' });
  status.textContent = '读取中…';
  root.append(trigger, status);
  let lastData = null;

  function update(data) {
    lastData = data;
    const rules = data && Array.isArray(data.rules) ? data.rules : [];
    const cases = data && Array.isArray(data.cases) ? data.cases.filter(c => c.expect && Object.prototype.hasOwnProperty.call(c.expect, ruleId)) : [];
    const pending = data && Array.isArray(data.proposals) ? data.proposals.filter(p => p.status === PENDING && p.case && p.case.expect && Object.prototype.hasOwnProperty.call(p.case.expect, ruleId)) : [];
    trigger.textContent = '测试用例 ' + cases.length;
    const available = rules.some(r => r.id === ruleId);
    let text = '';
    let warn = false;
    if (!available) {
      text = '不可评';
      warn = true;
    } else {
      const score = data && data.scores ? data.scores[ruleId] : null;
      if (score && typeof score === 'object') {
        const total = Number(score.total) || 0;
        const correct = Number(score.correct) || 0;
        if (total > 0) text = '最近成绩 ' + correct + '/' + total;
        else { text = '最近成绩 0/0 · 无可计分断言'; warn = true; }
      } else text = '未评测';
    }
    if (pending.length) text += ' · 待审 ' + pending.length;
    status.textContent = text;
    status.classList.toggle('is-warn', warn);
  }

  function error(message) {
    if (lastData) return;
    trigger.textContent = '测试用例';
    status.textContent = '读取失败';
    status.classList.add('is-warn');
    status.title = String(message || '');
  }

  return { el: root, update: update, error: error };
}

export function openRuleTests(options) {
  options = options || {};
  const panel = dialog(options.title || 'AutoCheck 测试用例');
  panel.el.classList.add('rule-tests-dialog');
  if (panel.body) { panel.body.replaceChildren(); panel.body.className = 'rt-body'; }
  if (panel.error) { panel.error.hidden = true; panel.error.textContent = ''; }
  if (panel.actions) panel.actions.hidden = true;
  const root = el('div', { class: 'rt-root' });
  if (panel.body) panel.body.append(root);
  let disposed = false;
  let confirmNode = null;
  let confirmPlan = null;
  panel.el.addEventListener('close', () => {
    disposed = true;
    if (typeof options.onClosed === 'function') { try { options.onClosed(); } catch (error) { /* closed */ } }
  });

  const state = {
    data: null, loading: true, loadError: null,
    ruleId: options.ruleId || null,
    selectedCases: new Set(),
    candidateOn: false, candidateText: '', candidateScope: new Set(), candidateTouched: false, candidateOrigin: '',
    temporaries: [], tempSeq: 0,
    tab: 'run', view: 'main', editor: null, review: null,
    result: null, resultMode: 'live', resultReference: null,
    banner: null,
    actionError: null, runError: null,
    confirmRemoveId: null, pendingRun: null, pendingDecide: null,
    busy: '', historyLoading: null,
  };

  function hasOwn(object, key) { return !!object && Object.prototype.hasOwnProperty.call(object, key); }

  function allScopes() {
    return state.data && Array.isArray(state.data.scope_options) ? state.data.scope_options.slice() : [];
  }

  function findRule(id) {
    const rules = state.data && Array.isArray(state.data.rules) ? state.data.rules : [];
    return rules.find(rule => rule.id === id) || null;
  }

  function normalizeScope(iterable) {
    const all = allScopes();
    const source = iterable instanceof Set ? iterable : new Set(Array.isArray(iterable) ? iterable : []);
    return all.filter(scope => source.has(scope));
  }

  function scopeOf(rule) {
    if (rule && Array.isArray(rule.scope)) return normalizeScope(rule.scope);
    return allScopes();
  }

  function scopeSame(first, second) {
    return first.join('|') === second.join('|');
  }

  function casesFor(id, data) {
    const source = (data || state.data || {}).cases || [];
    return source.filter(item => item && item.expect && hasOwn(item.expect, id));
  }

  function proposalsFor(id, data) {
    const source = (data || state.data || {}).proposals || [];
    return source.filter(item => item.status === PENDING && item.case && item.case.expect && hasOwn(item.case.expect, id));
  }

  function ruleChoices() {
    const list = ((state.data && state.data.rules) || []).map(rule => ({ id: rule.id, text: rule.text || '', available: true }));
    if (state.ruleId && state.ruleId !== 'NEW' && !list.some(item => item.id === state.ruleId)) {
      list.push({ id: state.ruleId, text: '不可评（规则已停用或不可见）', available: false });
    }
    if (!list.some(item => item.id === 'NEW')) list.push({ id: 'NEW', text: '新规则（试跑，不保存）', available: true });
    return list;
  }

  function getDraft() {
    if (typeof options.getDraft !== 'function') return null;
    try { return options.getDraft(); } catch (error) { return null; }
  }

  function draftDiffers(id) {
    if (!id || id === 'NEW') return false;
    const base = findRule(id);
    const draft = getDraft();
    if (!base || !draft) return false;
    if (draft.id && draft.id !== id) return false;
    const draftText = String(draft.text === undefined ? '' : draft.text);
    const baseText = String(base.text === undefined ? '' : base.text);
    if (draftText !== baseText) return true;
    const draftScope = normalizeScope(Array.isArray(draft.scope) ? draft.scope : allScopes());
    return !scopeSame(draftScope, scopeOf(base));
  }

  function setBanner(text, type) {
    state.banner = text ? { text: String(text), type: type || 'info' } : null;
  }

  function clearConfirm() {
    if (confirmNode && confirmNode.parentNode) confirmNode.parentNode.removeChild(confirmNode);
    confirmNode = null;
    confirmPlan = null;
  }

  function notifySummary(data) {
    if (typeof options.onSummaryChange === 'function') {
      try { options.onSummaryChange(data); } catch (error) { /* summary refresh is optional */ }
    }
  }

  function initializeAfterLoad(data, first) {
    if (!first) return;
    if (!state.ruleId) {
      const firstRule = (data.rules || [])[0];
      state.ruleId = firstRule ? firstRule.id : 'NEW';
    }
    state.selectedCases = state.ruleId === 'NEW' ? new Set() : new Set(casesFor(state.ruleId, data).map(item => item.id));
    if (state.ruleId === 'NEW') {
      state.candidateOn = true;
      state.candidateTouched = true;
      if (!state.candidateOrigin) state.candidateOrigin = '新规则试跑';
      state.candidateScope = new Set(allScopes());
    }
    if (options.candidate && typeof options.candidate === 'object') {
      const candidate = options.candidate;
      const base = findRule(state.ruleId);
      state.candidateOn = true;
      state.candidateTouched = true;
      state.candidateText = typeof candidate.text === 'string' ? candidate.text : (base ? String(base.text || '') : '');
      const chosen = Array.isArray(candidate.scope) ? candidate.scope : (base && Array.isArray(base.scope) ? base.scope : allScopes());
      state.candidateScope = new Set(chosen);
      state.candidateOrigin = options.candidateOrigin || '来自规则提案建议';
    }
    if (state.ruleId !== 'NEW' && !findRule(state.ruleId)) state.candidateOn = false;
  }

  async function boot() {
    state.loading = true;
    state.loadError = null;
    state.data = null;
    state.banner = null;
    state.result = null;
    state.view = 'main';
    state.editor = null;
    state.review = null;
    state.tab = options.evaluationId ? 'history' : 'run';
    draw();
    let data;
    try { data = await api('/api/owner/autocheck/tests/read', {}); }
    catch (error) {
      if (disposed) return;
      state.loading = false;
      state.loadError = error;
      draw();
      return;
    }
    if (disposed) return;
    state.data = data;
    state.loading = false;
    initializeAfterLoad(data, true);
    notifySummary(data);
    if (options.evaluationId) {
      let reference = null;
      if (Array.isArray(options.expectedCandidates) && options.expectedCandidates.length) {
        const alternatives = options.expectedCandidates.map(entry => ({
          expectedCandidate: entry && (entry.candidate || entry.expectedCandidate) || {},
          expectedRuleId: entry && entry.ruleId !== undefined ? entry.ruleId : (entry ? entry.expectedRuleId : null),
        })).filter(entry => entry.expectedCandidate && typeof entry.expectedCandidate === 'object');
        if (alternatives.length) reference = { alternatives: alternatives, label: options.referenceLabel || '规则提案建议' };
      } else if (options.expectedCandidate) {
        reference = {
          alternatives: [{ expectedCandidate: options.expectedCandidate, expectedRuleId: options.expectedRuleId || options.ruleId || null }],
          label: options.referenceLabel || '规则提案建议',
        };
      }
      await viewEvaluation(options.evaluationId, { silent: true, reference: reference });
    } else {
      draw();
    }
  }

  async function reloadData() {
    const previous = state.data;
    const data = await api('/api/owner/autocheck/tests/read', {});
    state.data = data;
    const id = state.ruleId;
    if (id && id !== 'NEW') {
      const bound = casesFor(id, data).map(item => item.id);
      const boundSet = new Set(bound);
      const previousIds = new Set(((previous && previous.cases) || []).map(item => item.id));
      for (const caseId of bound) {
        if (!state.selectedCases.has(caseId) && !previousIds.has(caseId)) state.selectedCases.add(caseId);
      }
      for (const caseId of Array.from(state.selectedCases)) {
        if (!boundSet.has(caseId)) state.selectedCases.delete(caseId);
      }
    }
    notifySummary(data);
    return data;
  }

  async function submitDecide(fields, handlers) {
    handlers = handlers || {};
    const key = stable(fields);
    let pending = state.pendingDecide;
    if (!pending || pending.key !== key) {
      const requestId = newRequestId('decide');
      const body = Object.assign({ request_id: requestId, policy_rev: state.data ? state.data.policy_rev : undefined }, fields);
      pending = { key: key, id: requestId, body: body };
      state.pendingDecide = pending;
    }
    try {
      const result = await api('/api/owner/autocheck/tests/decide', pending.body);
      if (state.pendingDecide === pending) state.pendingDecide = null;
      if (disposed) return { ok: true, result: result };
      let refreshed = null;
      let refreshError = null;
      try { refreshed = await reloadData(); } catch (error) { refreshError = error; }
      if (disposed) return { ok: true, result: result };
      if (handlers.success) handlers.success(result, refreshed, refreshError);
      return { ok: true, result: result, refreshed: refreshed, refreshError: refreshError };
    } catch (error) {
      if (disposed) return { ok: false, error: error };
      if (isConflictError(error)) {
        if (state.pendingDecide === pending) state.pendingDecide = null;
        let refreshed = null;
        let refreshError = null;
        try { refreshed = await reloadData(); } catch (failure) { refreshError = failure; }
        if (disposed) return { ok: false, error: error, conflict: true };
        if (handlers.conflict) handlers.conflict(error, refreshed, refreshError);
      } else if (handlers.error) {
        handlers.error(error);
      }
      return { ok: false, error: error, conflict: isConflictError(error) };
    }
  }

  function conflictText(error, actionLabel) {
    const code = errorCode(error);
    return actionLabel + '未完成：提案、策略或用例版本已变化（' + (code || '版本冲突') + '）。已重新读取最新内容，请核对后重试或拒绝过时提案。' +
      (error && error.message ? ' ' + error.message : '');
  }

  function changeRule(id) {
    state.ruleId = id;
    state.selectedCases = new Set(id === 'NEW' ? [] : casesFor(id).map(item => item.id));
    state.candidateOn = id === 'NEW';
    state.candidateText = '';
    state.candidateTouched = id === 'NEW';
    state.candidateOrigin = id === 'NEW' ? '新规则试跑' : '';
    state.candidateScope = new Set(allScopes());
    state.pendingRun = null;
    state.runError = null;
    state.actionError = null;
    state.confirmRemoveId = null;
    state.banner = null;
    state.editor = null;
    state.view = 'main';
    state.tab = 'run';
    state.busy = '';
    clearConfirm();
    draw();
  }

  function draw(top) {
    if (disposed) return;
    clearConfirm();
    root.replaceChildren();
    if (state.loading) {
      root.append(el('p', { class: 'rt-loading', text: '正在读取用例、提案与评测记录…' }));
      if (top !== false && panel.body) panel.body.scrollTop = 0;
      return;
    }
    if (state.loadError) {
      root.append(renderLoadError());
      if (top !== false && panel.body) panel.body.scrollTop = 0;
      return;
    }
    root.append(renderHead());
    if (state.banner) root.append(renderBanner());
    root.append(renderTabs());
    const pane = el('div', { class: 'rt-pane' });
    root.append(pane);
    try {
      if (state.tab === 'run') {
        if (state.view === 'editor') renderEditor(pane);
        else if (state.view === 'result') renderResult(pane, false);
        else renderRun(pane);
      } else if (state.tab === 'proposals') {
        if (state.view === 'proposalReview') renderProposalReview(pane);
        else renderProposalsList(pane);
      } else {
        if (state.view === 'result') renderResult(pane, true);
        else renderHistoryList(pane);
      }
    } catch (error) {
      pane.replaceChildren(el('div', { class: 'rt-warning rt-mismatch', role: 'alert' }, '界面显示失败：' + String(error && error.message || error)));
    }
    if (top !== false && panel.body) panel.body.scrollTop = 0;
  }

  function renderLoadError() {
    const box = el('div', { class: 'rt-load-error' });
    box.append(el('p', { class: 'rt-error', role: 'alert', text: '读取用例与评测记录失败：' + String(state.loadError && state.loadError.message || state.loadError) }));
    box.append(actionButton('重新读取', () => boot()));
    return box;
  }

  function renderHead() {
    const data = state.data || {};
    return el('div', { class: 'rt-head' },
      el('div', { class: 'rt-head-main' },
        el('strong', { text: '规则测试用例与对比' }),
        el('span', { class: 'rt-muted rt-small', text: '策略版本 v' + (data.policy_rev === undefined ? '?' : data.policy_rev) + ' · 预期由库主确认。用例和评测快照（含临时样例）供本库 Agent 查看。仅填可发给审查模型的合成内容。运行可能计费。' })));
  }

  function renderBanner() {
    const type = state.banner.type || 'info';
    return el('div', { class: 'rt-banner rt-banner-' + type, role: type === 'error' ? 'alert' : 'status', text: state.banner.text });
  }

  function renderTabs() {
    const data = state.data || {};
    const pending = (data.proposals || []).filter(item => item.status === PENDING).length;
    const evaluations = (data.evaluations || []).length;
    const specs = [['run', '用例与运行'], ['proposals', '待审提案（' + pending + '）'], ['history', '评测历史（' + evaluations + '）']];
    const tabs = el('div', { class: 'rt-tabs', role: 'tablist' });
    specs.forEach(spec => {
      const active = state.tab === spec[0];
      const tab = actionButton(spec[1], () => switchTab(spec[0]), 'rt-tab');
      tab.setAttribute('role', 'tab');
      tab.setAttribute('aria-selected', active ? 'true' : 'false');
      tab.setAttribute('aria-pressed', active ? 'true' : 'false');
      tabs.append(tab);
    });
    return tabs;
  }

  function switchTab(id) {
    if (state.busy) return;
    if (id === state.tab && state.view === 'main') return;
    if (state.view === 'editor') {
      setBanner('请先完成或取消当前用例编辑，再切换面板。', 'error');
      draw(false);
      return;
    }
    state.tab = id;
    state.view = 'main';
    state.editor = null;
    state.review = null;
    state.result = null;
    state.resultReference = null;
    state.banner = null;
    state.actionError = null;
    state.runError = null;
    state.confirmRemoveId = null;
    state.historyLoading = null;
    state.busy = '';
    clearConfirm();
    draw();
  }

  async function viewEvaluation(id, opts) {
    opts = opts || {};
    if (state.busy) return;
    state.historyLoading = id;
    state.tab = 'history';
    state.view = 'main';
    state.result = null;
    state.resultReference = opts.reference || null;
    state.banner = null;
    if (!opts.silent) draw();
    let detail;
    try { detail = await api('/api/owner/autocheck/tests/read', { id: id }); }
    catch (error) {
      if (disposed) return;
      state.historyLoading = null;
      state.tab = 'history';
      state.view = 'main';
      setBanner('读取评测 ' + id + ' 失败：' + String(error && error.message || error), 'error');
      draw();
      return;
    }
    if (disposed) return;
    state.historyLoading = null;
    state.result = detail;
    state.resultMode = 'history';
    state.view = 'result';
    state.tab = 'history';
    draw();
    const title = root.querySelector('.rt-result-title');
    if (title && typeof title.focus === 'function') title.focus();
  }

  function renderHistoryList(pane) {
    const evaluations = (state.data && state.data.evaluations) || [];
    pane.append(el('p', { class: 'rt-note', text: '这里只读回看历史评测，不会重新调用模型；当前正式成绩以规则行与最新评分记录为准。' }));
    if (state.historyLoading) pane.append(el('p', { class: 'rt-loading', text: '正在读取 ' + state.historyLoading + '…' }));
    if (!evaluations.length) {
      pane.append(el('p', { class: 'rt-empty', text: '暂无评测记录' }));
      return;
    }
    evaluations.forEach(evaluation => {
      const stale = evaluation.current === false;
      const row = el('div', { class: 'rt-history-row' + (stale ? ' is-stale' : ''), dataset: { evalId: evaluation.id } });
      const main = el('div', { class: 'rt-history-main' });
      main.append(el('div', { class: 'rt-history-title', text: evaluation.id + ' · ' + (evaluation.rule_id ? '规则 ' + evaluation.rule_id : '评测') + ' · ' + (evaluation.current === false ? '已失效' : '当前有效') }));
      main.append(el('div', { class: 'rt-history-meta', text: formatTime(evaluation.at) + ' · 策略 v' + (evaluation.policy_rev === undefined ? '?' : evaluation.policy_rev) + ' · 实际调用 ' + (evaluation.calls === undefined ? '?' : evaluation.calls) + ' 次' }));
      const badges = el('div', { class: 'rt-badges' });
      if (evaluation.current === false) badges.append(el('span', { class: 'rt-badge rt-badge-error', text: '旧结果 · 已失效' }));
      else if (evaluation.current === true) badges.append(el('span', { class: 'rt-badge rt-badge-ok', text: '当前有效' }));
      else badges.append(el('span', { class: 'rt-badge', text: '有效性未知' }));
      if (evaluation.rule_id === 'NEW') badges.append(el('span', { class: 'rt-badge', text: '新规则试跑' }));
      const view = actionButton('查看 ' + evaluation.id, () => viewEvaluation(evaluation.id), 'rt-link');
      view.dataset.eval = evaluation.id;
      row.append(main, badges, view);
      pane.append(row);
    });
  }

  function openProposalReview(proposal) {
    if (state.busy) return;
    state.tab = 'proposals';
    state.view = 'proposalReview';
    state.review = { proposal: proposal };
    state.banner = null;
    state.actionError = null;
    state.confirmRemoveId = null;
    draw();
    const heading = root.querySelector('.rt-review-title');
    if (heading && typeof heading.focus === 'function') heading.focus();
  }

  function renderProposalCard(proposal, pending) {
    const card = el('article', { class: 'rt-proposal-card', dataset: { proposalId: proposal.id } });
    const head = el('div', { class: 'rt-proposal-head' });
    head.append(el('strong', { class: 'rt-proposal-title', text: proposal.id + ' · ' + (proposal.case && proposal.case.name || '（未命名）') }));
    head.append(el('span', { class: 'rt-badge ' + (pending ? 'rt-badge-warn' : (proposal.status === '已批准' ? 'rt-badge-ok' : '')), text: proposal.status || '未知状态' }));
    card.append(head);
    const relation = proposal.case_id
      ? ('修订建议：' + proposal.case_id + ' · 基于修订 ' + (proposal.rev === undefined ? '?' : proposal.rev))
      : '新增正式用例建议';
    card.append(el('p', { class: 'rt-proposal-meta', text: relation + ' · 提交时策略版本 v' + (proposal.policy_rev === undefined ? '?' : proposal.policy_rev) }));
    if (proposal.case) card.append(el('p', { class: 'rt-proposal-meta', text: '期望：' + expectText(proposal.case.expect) + ' · 依据：' + truncate(proposal.case.basis, 70) }));
    const actions = el('div', { class: 'rt-proposal-actions' });
    actions.append(actionButton(pending ? '审阅提案' : '查看提案', () => openProposalReview(proposal), 'rt-link'));
    if (proposal.evaluation_id) {
      const ref = actionButton('查看评测 ' + proposal.evaluation_id, () => { if (!state.busy) viewEvaluation(proposal.evaluation_id); }, 'rt-link');
      actions.append(ref);
    }
    card.append(actions);
    return card;
  }

  function renderProposalsList(pane) {
    const all = (state.data && state.data.proposals) || [];
    const pending = all.filter(item => item.status === PENDING);
    const handled = all.filter(item => item.status !== PENDING);
    pane.append(el('p', { class: 'rt-note', text: '用例提案由 Agent 或工具提出，只有库主批准后才会写入正式用例。批准与拒绝都不会自动运行模型评测。待审提案 ' + pending.length + ' 条。' }));
    if (!all.length) {
      pane.append(el('p', { class: 'rt-empty', text: '暂无待审用例提案' }));
      return;
    }
    if (pending.length) {
      const section = el('section', { class: 'rt-section' });
      section.append(el('h4', { text: '待审提案（' + pending.length + '）' }));
      pending.forEach(item => section.append(renderProposalCard(item, true)));
      pane.append(section);
    } else if (!handled.length) {
      pane.append(el('p', { class: 'rt-empty', text: '暂无待审用例提案' }));
    }
    if (handled.length) {
      const section = el('section', { class: 'rt-section' });
      section.append(el('h4', { text: '已处理提案（' + handled.length + '）' }));
      handled.forEach(item => section.append(renderProposalCard(item, false)));
      pane.append(section);
    }
  }

  function readOnlyCase(caseData) {
    const box = el('div', { class: 'rt-readonly-case' });
    const list = el('dl', { class: 'rt-kv' });
    list.append(el('dt', { text: '用例名称' }), el('dd', { text: caseData && caseData.name || '（未命名）' }));
    list.append(el('dt', { text: '期望' }), el('dd', { text: expectText(caseData && caseData.expect) }));
    list.append(el('dt', { text: '人工依据' }), el('dd', { text: caseData && caseData.basis || '（未填写）' }));
    box.append(list);
    box.append(el('h5', { text: '模拟样例（不代表读取真实文件）' }));
    box.append(el('pre', { class: 'rt-sample', text: formatSample(caseData && caseData.sample) }));
    return box;
  }

  function caseDiffs(oldCase, nextCase) {
    const diffs = [];
    if (!oldCase || !nextCase) return diffs;
    if (String(oldCase.name || '') !== String(nextCase.name || '')) {
      diffs.push({ label: '用例名称', before: String(oldCase.name || '（空）'), after: String(nextCase.name || '（空）') });
    }
    if (stable(oldCase.sample || null) !== stable(nextCase.sample || null)) {
      diffs.push({ label: '输入（模拟样例）', before: formatSample(oldCase.sample), after: formatSample(nextCase.sample) });
    }
    const oldExpect = oldCase.expect || {};
    const nextExpect = nextCase.expect || {};
    const ids = Array.from(new Set(Object.keys(oldExpect).concat(Object.keys(nextExpect))));
    ids.forEach(id => {
      const before = oldExpect[id];
      const after = nextExpect[id];
      if (before !== after) {
        diffs.push({ label: '期望 · ' + id, before: before ? (EXPECT_LABELS[before] || String(before)) : '不列入', after: after ? (EXPECT_LABELS[after] || String(after)) : '不列入' });
      }
    });
    if (String(oldCase.basis || '') !== String(nextCase.basis || '')) {
      diffs.push({ label: '人工依据', before: String(oldCase.basis || '（空）'), after: String(nextCase.basis || '（空）') });
    }
    return diffs;
  }

  function renderProposalReview(pane) {
    const proposal = state.review && state.review.proposal;
    if (!proposal) { state.view = 'main'; draw(); return; }
    const pending = proposal.status === PENDING;
    const back = actionButton('返回提案列表', () => { if (state.busy) return; state.review = null; state.view = 'main'; state.tab = 'proposals'; state.banner = null; draw(); });
    back.disabled = !!state.busy;
    pane.append(el('div', { class: 'rt-subhead' }, back, el('h3', { class: 'rt-review-title', tabindex: '-1', text: (pending ? '审阅提案 ' : '查看提案 ') + proposal.id })));
    const meta = el('div', { class: 'rt-result-meta' });
    meta.append(el('span', { class: 'rt-badge ' + (pending ? 'rt-badge-warn' : (proposal.status === '已批准' ? 'rt-badge-ok' : '')), text: proposal.status || '未知状态' }));
    meta.append(el('span', { text: proposal.case_id ? ('修订 ' + proposal.case_id + ' · 基于修订 ' + (proposal.rev === undefined ? '?' : proposal.rev)) : '新增正式用例' }));
    meta.append(el('span', { text: '提交时策略版本 v' + (proposal.policy_rev === undefined ? '?' : proposal.policy_rev) }));
    if (proposal.evaluation_id) {
      meta.append(actionButton('查看评测 ' + proposal.evaluation_id, () => { if (!state.busy) viewEvaluation(proposal.evaluation_id); }, 'rt-link'));
    }
    pane.append(meta);

    if (!pending) {
      pane.append(el('p', { class: 'rt-note', text: '该提案已处理，以下为提案提交的建议内容（只读）；正式入库内容请查看当前正式用例或相关评测。' }));
      pane.append(readOnlyCase(proposal.case || {}));
      return;
    }

    const currentCase = proposal.case_id ? (state.data.cases || []).find(item => item.id === proposal.case_id) || null : null;
    const revisionStale = !!proposal.case_id && (!currentCase || proposal.rev === undefined || currentCase.rev !== proposal.rev);
    const policyStale = proposal.policy_rev !== undefined && state.data.policy_rev !== undefined && proposal.policy_rev !== state.data.policy_rev;
    let blockedReason = '';
    if (policyStale) blockedReason = '提案基于策略版本 v' + proposal.policy_rev + '，当前已到 v' + state.data.policy_rev + '；提案可能已过时。请拒绝后让 Agent 基于最新策略重新提案，不能直接覆盖。';
    else if (revisionStale) blockedReason = proposal.case_id + ' 当前已不是提案所基于的修订 ' + (proposal.rev === undefined ? '?' : proposal.rev) + '（可能已更新或移除）；不能直接批准过时的修订建议，请拒绝后让 Agent 基于最新版重新提案。';

    if (policyStale) pane.append(el('div', { class: 'rt-warning', role: 'note', text: blockedReason }));
    if (proposal.case_id) {
      if (revisionStale) {
        pane.append(el('div', { class: 'rt-warning', role: 'note', text: blockedReason }));
      } else {
        pane.append(el('p', { class: 'rt-note', text: '以下按输入、期望、依据逐项对比提案内容与当前正式版 ' + currentCase.id + '（修订 ' + currentCase.rev + '）；批准前不会改变正式用例。' }));
        const diffs = caseDiffs(currentCase, proposal.case || {});
        if (!diffs.length) pane.append(el('p', { class: 'rt-empty', text: '提案建议与当前正式版相同，没有差异。' }));
        else {
          const diffBox = el('div', { class: 'rt-review-diffs' });
          diffs.forEach(diff => {
            const card = el('div', { class: 'rt-diff-card' });
            card.append(el('h5', { text: diff.label }));
            card.append(el('div', { class: 'rt-diff-grid' },
              el('div', { class: 'rt-diff-side' }, el('span', { class: 'rt-diff-tag', text: '当前正式版' }), el('div', { class: 'rt-pre', text: diff.before })),
              el('div', { class: 'rt-diff-side' }, el('span', { class: 'rt-diff-tag', text: '提案 / 最终内容（可修改）' }), el('div', { class: 'rt-pre', text: diff.after }))));
            diffBox.append(card);
          });
          pane.append(diffBox);
        }
      }
    } else {
      pane.append(el('p', { class: 'rt-note', text: '新增正式用例建议：批准前的最终内容如下，可直接修改后批准；批准后才会写入正式集。' }));
    }

    const form = createCaseForm(proposal.case || {}, { rules: state.data.rules || [], newRuleOnly: false });
    pane.append(form.el);
    const actions = el('div', { class: 'action-bar rt-proposal-actions' });
    const approve = button('批准并采用', async () => {
      if (state.busy) return;
      let finalCase;
      try { finalCase = form.read(); }
      catch (error) { return; }
      const modified = stable(finalCase) !== stable(proposal.case);
      const fields = { action: 'save', id: proposal.id, case: finalCase };
      if (proposal.case_id) { fields.case_id = proposal.case_id; fields.rev = proposal.rev; }
      state.busy = 'decide';
      const setBusy = flag => { approve.disabled = flag; reject.disabled = flag; back.disabled = flag; approve.textContent = flag ? '保存中…' : '批准并采用'; };
      setBusy(true);
      await submitDecide(fields, {
        success: (result, refreshed, refreshError) => {
          state.busy = '';
          state.review = null;
          state.tab = 'proposals';
          state.view = 'main';
          const status = result && result.status ? '（' + result.status + '）' : '';
          let text = '已批准提案 ' + proposal.id + status + '：最终内容' + (modified ? '已按库主修改保存' : '已按建议采用') + '。';
          if (refreshError) text += ' 刷新列表失败：' + String(refreshError.message || refreshError);
          setBanner(text, 'success');
          draw();
        },
        error: error => {
          state.busy = '';
          setBusy(false);
          form.showError('批准未完成：' + String(error && error.message || error) + '。可再次点击“批准并采用”用同一请求号重试（最终内容不变时不会重复生效）。');
        },
        conflict: (error, refreshed, refreshError) => {
          state.busy = '';
          state.review = null;
          state.tab = 'proposals';
          state.view = 'main';
          setBanner(conflictText(error, '批准') + (refreshError ? '（刷新失败：' + String(refreshError.message || refreshError) + '）' : ''), 'error');
          draw();
        },
      });
    }, true);
    approve.disabled = !!blockedReason;
    if (blockedReason) approve.title = blockedReason;
    const reject = actionButton('拒绝提案', async () => {
      if (state.busy) return;
      state.busy = 'decide';
      const setBusy = flag => { approve.disabled = flag || !!blockedReason; reject.disabled = flag; back.disabled = flag; reject.textContent = flag ? '处理中…' : '拒绝提案'; };
      setBusy(true);
      await submitDecide({ action: 'reject', id: proposal.id }, {
        success: (result, refreshed, refreshError) => {
          state.busy = '';
          state.review = null;
          state.tab = 'proposals';
          state.view = 'main';
          let text = '已拒绝提案 ' + proposal.id + '；正式用例未被改动。';
          if (refreshError) text += ' 刷新列表失败：' + String(refreshError.message || refreshError);
          setBanner(text, 'success');
          draw();
        },
        error: error => {
          state.busy = '';
          setBusy(false);
          form.showError('拒绝未完成：' + String(error && error.message || error) + '。可再次点击“拒绝提案”用同一请求号重试。');
        },
        conflict: (error, refreshed, refreshError) => {
          state.busy = '';
          state.review = null;
          state.tab = 'proposals';
          state.view = 'main';
          setBanner(conflictText(error, '拒绝') + (refreshError ? '（刷新失败：' + String(refreshError.message || refreshError) + '）' : ''), 'error');
          draw();
        },
      });
    }, 'rt-danger-link');
    actions.append(reject, approve);
    pane.append(actions);
    if (blockedReason) pane.append(el('p', { class: 'rt-note', text: blockedReason }));
    pane.append(el('p', { class: 'rt-note', text: '批准会保存库主当前看到的最终四字段（名称、模拟样例、期望、依据）；不会自动运行模型评测。拒绝只改变提案状态，不改正式用例。' }));
  }

  function selectedFormalIds() {
    if (state.ruleId === 'NEW') return [];
    return casesFor(state.ruleId).filter(item => state.selectedCases.has(item.id)).map(item => item.id);
  }

  function activeTempCases() {
    return state.temporaries.filter(item => item.active !== false).map(item => deepClone(item.case));
  }

  function updateRunStatus() {
    if (disposed) return;
    const status = root.querySelector('.rt-run-status');
    if (!status) return;
    const formalCount = state.ruleId === 'NEW' ? 0 : casesFor(state.ruleId).filter(item => state.selectedCases.has(item.id)).length;
    const tempCount = state.temporaries.filter(item => item.active !== false).length;
    const total = formalCount + tempCount;
    const perCase = state.candidateOn ? 2 : 1;
    status.textContent = '已选择：正式用例 ' + formalCount + ' 条、临时用例 ' + tempCount + ' 条；' +
      (state.candidateOn ? '含候选对比，最多 ' + (total * perCase) + ' 次调用。' : '仅当前策略，最多 ' + (total * perCase) + ' 次调用。') +
      (total === 0 ? ' 请先选择或添加用例。' : '');
    const runButton = root.querySelector('.rt-run-actions button');
    if (runButton) {
      runButton.disabled = total === 0 || !!state.busy;
      runButton.textContent = state.busy === 'run' ? '运行中…' : '运行评测…';
    }
  }

  function openEditor(mode, originalCase, tempId) {
    if (state.busy) return;
    let initial;
    if (mode === 'formal-edit') initial = deepClone(originalCase);
    else if (mode === 'temp-edit') {
      const temp = state.temporaries.find(item => item.id === tempId);
      if (!temp) return;
      initial = deepClone(temp.case);
      if (state.ruleId === 'NEW' && (!initial.expect || !Object.keys(initial.expect).length)) initial.expect = { NEW: 'allow' };
    } else if (mode === 'temp-add' || mode === 'formal-add') {
      initial = { name: '', sample: null, expect: expectationInitial(state.ruleId, null), basis: '' };
    } else return;
    state.editor = { mode: mode, original: originalCase ? deepClone(originalCase) : null, tempId: tempId || null, initial: initial, newRuleOnly: state.ruleId === 'NEW' && (mode === 'temp-add' || mode === 'temp-edit') };
    state.tab = 'run';
    state.view = 'editor';
    state.banner = null;
    state.runError = null;
    state.actionError = null;
    state.confirmRemoveId = null;
    draw();
  }

  function renderEditor(pane) {
    const editor = state.editor;
    if (!editor) { state.view = 'main'; draw(); return; }
    const mode = editor.mode;
    const isTemp = mode === 'temp-add' || mode === 'temp-edit';
    let title = '编辑用例';
    if (mode === 'formal-add') title = '新增正式用例';
    else if (mode === 'formal-edit') title = '修订正式用例 ' + editor.original.id + ' · 基于修订 ' + editor.original.rev;
    else if (mode === 'temp-add') title = '添加临时用例';
    else if (mode === 'temp-edit') title = '编辑临时用例';
    const back = actionButton('取消并返回', () => {
      if (state.busy) return;
      state.editor = null;
      state.tab = 'run';
      state.view = 'main';
      state.banner = null;
      draw();
    });
    back.disabled = !!state.busy;
    pane.append(el('div', { class: 'rt-subhead' }, back, el('h3', { class: 'rt-editor-title', tabindex: '-1', text: title })));
    pane.append(el('p', { class: 'rt-note', text: isTemp ? '临时用例只用于本次试跑，会保留评测快照，不计正式成绩；可以稍后在运行面板勾选是否纳入。' : '保存后立即成为正式用例，不会自动运行模型评测；如要对比规则修改，请返回后使用“与候选规则对比”。' }));
    const form = createCaseForm(editor.initial, { rules: state.data.rules || [], newRuleOnly: editor.newRuleOnly });
    pane.append(form.el);
    const actions = el('div', { class: 'action-bar rt-editor-actions' });

    if (mode === 'formal-add' || mode === 'formal-edit') {
      const isAdd = mode === 'formal-add';
      const primaryLabel = isAdd ? '保存新增正式用例' : '保存为修订（基于修订 ' + editor.original.rev + '）';
      const beforeIds = new Set((state.data.cases || []).map(item => item.id));
      const primary = button(primaryLabel, async () => {
        if (state.busy) return;
        let payloadCase;
        try { payloadCase = form.read(); }
        catch (error) { return; }
        if (!isAdd) {
          const current = (state.data.cases || []).find(item => item.id === editor.original.id);
          if (!current || current.rev !== editor.original.rev) {
            form.showError('正式用例 ' + editor.original.id + ' 已被更新或移除，不能基于旧修订保存。请取消返回用例列表，读取最新内容后重新打开。');
            return;
          }
        }
        const fields = isAdd ? { action: 'save', case: payloadCase } : { action: 'save', case_id: editor.original.id, rev: editor.original.rev, case: payloadCase };
        state.busy = 'decide';
        primary.disabled = true;
        primary.textContent = isAdd ? '保存中…' : '保存中…';
        await submitDecide(fields, {
          success: (result, refreshed, refreshError) => {
            state.busy = '';
            state.editor = null;
            state.tab = 'run';
            state.view = 'main';
            let text = isAdd ? '已新增正式用例。' : '已保存 ' + editor.original.id + ' 的新修订。';
            if (refreshed) {
              if (isAdd) {
                const created = (refreshed.cases || []).find(item => !beforeIds.has(item.id));
                if (created) text = '已新增正式用例 ' + created.id + '（修订 ' + created.rev + '）：' + created.name + '。';
              } else {
                const updated = (refreshed.cases || []).find(item => item.id === editor.original.id);
                if (updated) text = '已保存正式用例 ' + updated.id + ' 的修订 ' + updated.rev + '。';
                else text = '已保存 ' + editor.original.id + ' 的修订；该用例可能已不在当前正式集中。';
              }
            }
            if (refreshError) text += ' 刷新列表失败：' + String(refreshError.message || refreshError);
            setBanner(text, 'success');
            draw();
          },
          error: error => {
            state.busy = '';
            primary.disabled = false;
            primary.textContent = primaryLabel;
            form.showError('保存未完成：' + String(error && error.message || error) + '。可再次点击“' + primaryLabel + '”用同一请求号重试（内容不变时不会重复生效）。');
          },
          conflict: (error, refreshed, refreshError) => {
            state.busy = '';
            primary.disabled = true;
            primary.textContent = primaryLabel;
            form.showError(conflictText(error, '保存') + (refreshError ? '（刷新失败：' + String(refreshError.message || refreshError) + '）' : '') + ' 请取消返回用例列表，重新打开要修订的用例。');
          },
        });
      }, true);
      primary.disabled = !!state.busy;
      actions.append(primary);
    } else {
      const primaryLabel = mode === 'temp-edit' ? '保存临时用例' : '加入临时用例';
      const primary = button(primaryLabel, () => {
        if (state.busy) return;
        let payloadCase;
        try { payloadCase = form.read(); }
        catch (error) { return; }
        if (mode === 'temp-add') {
          state.tempSeq += 1;
          state.temporaries.push({ id: 'tmp-' + state.tempSeq, case: payloadCase, active: true });
        } else {
          const temp = state.temporaries.find(item => item.id === editor.tempId);
          if (temp) temp.case = payloadCase;
        }
        state.editor = null;
        state.tab = 'run';
        state.view = 'main';
        state.banner = { text: mode === 'temp-add' ? '已加入临时用例（未纳入正式集，不计正式成绩）。' : '已更新临时用例（仍未纳入正式集，不计正式成绩）。', type: 'success' };
        draw();
      }, true);
      primary.disabled = !!state.busy;
      actions.append(primary);
    }
    pane.append(actions);
  }

  function applyDraftCandidate() {
    const draft = getDraft();
    if (!draft) { state.runError = { text: '当前没有可用的规则草稿。', retryable: false }; draw(false); return; }
    state.candidateOn = true;
    state.candidateText = typeof draft.text === 'string' ? draft.text : '';
    state.candidateScope = new Set(Array.isArray(draft.scope) ? draft.scope : allScopes());
    state.candidateTouched = true;
    state.candidateOrigin = '编辑中的规则草稿（未保存）';
    state.runError = null;
    state.actionError = null;
    state.banner = null;
    clearConfirm();
    draw(false);
  }

  function renderCandidateSection(pane, base, isNew) {
    const section = el('section', { class: 'rt-section rt-candidate-section' });
    section.append(el('h4', { text: '候选规则对比（可选）' }));
    if (!isNew && draftDiffers(state.ruleId)) {
      const note = el('div', { class: 'rt-draft-note', role: 'status' });
      note.append(el('span', { text: '检测到未保存的规则草稿（与已保存版本不同）。' }));
      const load = actionButton('填入当前草稿', () => { if (!state.busy) applyDraftCandidate(); }, 'rt-link');
      load.disabled = !!state.busy;
      note.append(load);
      section.append(note);
    }
    const check = el('input', { type: 'checkbox', checked: state.candidateOn, disabled: isNew || !!state.busy, 'aria-label': '与候选规则对比' });
    check.onchange = () => {
      if (isNew) { check.checked = true; return; }
      state.candidateOn = check.checked;
      if (state.candidateOn) {
        const rule = findRule(state.ruleId);
        if (!state.candidateTouched) {
          state.candidateText = rule ? String(rule.text || '') : '';
          state.candidateScope = new Set(rule ? scopeOf(rule) : allScopes());
          state.candidateTouched = true;
          state.candidateOrigin = '自定义候选';
        } else if (!state.candidateOrigin) state.candidateOrigin = '自定义候选';
      }
      state.runError = null;
      clearConfirm();
      draw(false);
    };
    section.append(el('label', { class: 'rt-check-line' }, check, isNew ? '试跑新规则（必须填写候选规则，不保存）' : '与候选规则对比（仅本次，不保存规则）'));
    if (!state.candidateOn) {
      section.append(el('p', { class: 'rt-muted rt-small', text: isNew ? '新规则试跑必须填写候选规则文字。' : '不勾选时只运行当前已保存规则，不产生两侧对比。' }));
      pane.append(section);
      return;
    }
    if (state.candidateOrigin) section.append(el('p', { class: 'rt-note', text: '候选来源：' + state.candidateOrigin + (isNew ? '' : '（仅本次对比，不保存规则）') }));
    const textArea = el('textarea', { rows: '3', 'aria-label': '候选规则文字', placeholder: isNew ? '填写拟试跑的新规则文字' : '留空沿用当前规则文字' });
    textArea.value = state.candidateText;
    textArea.disabled = !!state.busy;
    textArea.oninput = () => { state.candidateText = textArea.value; state.candidateTouched = true; state.runError = null; clearConfirm(); updateRunStatus(); };
    section.append(el('label', { class: 'owner-field' }, '候选规则文字', textArea));

    const scopeDetails = el('details', { class: 'rt-scope-details' });
    const summary = el('summary');
    const summaryText = el('span');
    function scopeText() {
      const chosen = normalizeScope(state.candidateScope);
      const all = allScopes();
      if (!chosen.length) return '未选择';
      if (all.length && chosen.length === all.length) return '全部';
      return chosen.join('、');
    }
    summary.append('候选适用范围：', summaryText);
    summaryText.textContent = scopeText();
    scopeDetails.append(summary);
    const fieldset = el('fieldset', { class: 'rt-scope-options' });
    fieldset.append(el('legend', { text: '选择候选实际覆盖的材料范围' }));
    const boxes = new Map();
    const all = allScopes();
    const allBox = el('input', { type: 'checkbox', 'aria-label': '候选适用范围 · 全部' });
    function refreshScopeBoxes() {
      const chosen = state.candidateScope;
      allBox.checked = all.length > 0 && all.every(scope => chosen.has(scope));
      allBox.indeterminate = chosen.size > 0 && !allBox.checked;
      all.forEach(scope => { const box = boxes.get(scope); if (box) box.checked = chosen.has(scope); });
      summaryText.textContent = scopeText();
      clearConfirm();
      updateRunStatus();
    }
    allBox.onchange = () => {
      if (allBox.checked) all.forEach(scope => state.candidateScope.add(scope));
      else all.forEach(scope => state.candidateScope.delete(scope));
      state.runError = null;
      refreshScopeBoxes();
    };
    fieldset.append(el('label', { class: 'rt-scope-all' }, allBox, '全部'));
    all.forEach(scope => {
      const box = el('input', { type: 'checkbox', 'aria-label': '候选适用范围 · ' + scope });
      box.checked = state.candidateScope.has(scope);
      box.onchange = () => {
        if (box.checked) state.candidateScope.add(scope);
        else state.candidateScope.delete(scope);
        state.runError = null;
        refreshScopeBoxes();
      };
      boxes.set(scope, box);
      fieldset.append(el('label', {}, box, scope));
    });
    scopeDetails.append(fieldset);
    section.append(scopeDetails);
    if (base) {
      const baselineDetails = el('details', { class: 'rt-baseline' });
      baselineDetails.append(el('summary', { text: '查看当前规则原文与范围' }));
      baselineDetails.append(el('p', { class: 'rt-pre', text: base.text || '（空）' }));
      baselineDetails.append(el('p', { class: 'rt-muted rt-small', text: '当前范围：' + (scopeOf(base).join('、') || '无') }));
      section.append(baselineDetails);
    }
    pane.append(section);
  }

  function renderFormalSection(pane, enabled) {
    const section = el('section', { class: 'rt-section rt-formal-section' });
    if (state.ruleId === 'NEW') {
      section.append(el('h4', { text: '正式用例' }));
      section.append(el('p', { class: 'rt-empty', text: '新规则试跑没有正式用例；请添加临时用例并设置新规则期望。' }));
      pane.append(section);
      return;
    }
    const cases = casesFor(state.ruleId);
    section.append(el('div', { class: 'rt-section-head' }, el('h4', { text: '正式用例（' + cases.length + '）' }),
      el('span', { class: 'rt-muted rt-small', text: '勾选要纳入本次运行的用例；可修订或移除。' })));
    if (!cases.length) {
      section.append(el('p', { class: 'rt-empty', text: '暂无正式用例' }));
    } else {
      if (enabled) {
        const bulk = el('div', { class: 'rt-bulk' });
        bulk.append(actionButton('全选', () => {
          if (state.busy) return;
          cases.forEach(item => state.selectedCases.add(item.id));
          root.querySelectorAll('input[data-case-check]').forEach(box => { box.checked = state.selectedCases.has(box.dataset.caseCheck); });
          state.runError = null; clearConfirm(); updateRunStatus();
        }), actionButton('全不选', () => {
          if (state.busy) return;
          cases.forEach(item => state.selectedCases.delete(item.id));
          root.querySelectorAll('input[data-case-check]').forEach(box => { box.checked = false; });
          state.runError = null; clearConfirm(); updateRunStatus();
        }));
        section.append(bulk);
      }
      const list = el('div', { class: 'rt-case-list' });
      cases.forEach(item => list.append(renderFormalCard(item, enabled)));
      section.append(list);
    }
    if (enabled) {
      const add = actionButton('新增正式用例', () => { if (!state.busy) openEditor('formal-add', null, null); });
      add.disabled = !!state.busy;
      section.append(el('div', { class: 'action-bar rt-section-actions' }, add));
    }
    pane.append(section);
  }

  function renderFormalCard(item, enabled) {
    const card = el('article', { class: 'rt-case-card', dataset: { caseId: item.id } });
    const checkbox = el('input', { type: 'checkbox', checked: state.selectedCases.has(item.id), disabled: !enabled || !!state.busy, dataset: { caseCheck: item.id }, 'aria-label': '纳入运行 · ' + item.id + ' ' + item.name });
    checkbox.onchange = () => {
      if (checkbox.checked) state.selectedCases.add(item.id);
      else state.selectedCases.delete(item.id);
      state.runError = null;
      clearConfirm();
      updateRunStatus();
    };
    const title = el('label', { class: 'rt-case-title' }, checkbox, el('strong', { text: item.name }));
    const badges = el('span', { class: 'rt-badges' });
    badges.append(el('span', { class: 'rt-badge', text: item.id + ' · 修订 ' + (item.rev === undefined ? '?' : item.rev) }));
    const unavailable = Object.keys(item.expect || {}).filter(id => !findRule(id));
    if (unavailable.length) badges.append(el('span', { class: 'rt-badge rt-badge-warn', text: '含不可评绑定：' + unavailable.join('、') }));
    const actions = el('div', { class: 'rt-case-actions' });
    if (state.confirmRemoveId === item.id) {
      actions.append(el('span', { class: 'rt-danger-text', text: '确认移除？旧评测保留。' }));
      const confirm = button('确认移除', () => { if (!state.busy) attemptRemove(item, { action: 'remove', case_id: item.id, rev: item.rev }); }, false);
      confirm.classList.add('rt-danger');
      confirm.disabled = !!state.busy;
      actions.append(confirm, actionButton('取消', () => { state.confirmRemoveId = null; state.actionError = null; draw(false); }, 'rt-link'));
    } else {
      const revise = actionButton('修订', () => { if (!state.busy) openEditor('formal-edit', item, null); }, 'rt-link rt-small-btn');
      revise.disabled = !!state.busy;
      revise.setAttribute('aria-label', '修订 ' + item.id + ' ' + item.name);
      const remove = actionButton('移除', () => { if (state.busy) return; state.confirmRemoveId = item.id; state.actionError = null; draw(false); }, 'rt-link rt-danger-link rt-small-btn');
      remove.disabled = !!state.busy;
      remove.setAttribute('aria-label', '移除 ' + item.id + ' ' + item.name);
      actions.append(revise, remove);
    }
    card.append(el('div', { class: 'rt-case-head' }, title, badges, actions));
    card.append(el('p', { class: 'rt-case-meta', text: '期望：' + expectText(item.expect) + ' · 依据：' + truncate(item.basis, 60) }));
    if (unavailable.length) card.append(el('p', { class: 'rt-warning rt-warning-inline', text: '绑定规则 ' + unavailable.join('、') + ' 当前不可评（不存在、已停用或不可见）；保留绑定，不计作范围排除。' }));
    const details = el('details', { class: 'rt-case-details' });
    details.append(el('summary', { text: '展开用例详情' }));
    const body = el('div', { class: 'rt-case-detail-body' });
    const list = el('dl', { class: 'rt-kv' });
    list.append(el('dt', { text: '编号 / 修订' }), el('dd', { text: item.id + ' · 修订 ' + (item.rev === undefined ? '?' : item.rev) }));
    list.append(el('dt', { text: '期望' }), el('dd', { text: expectText(item.expect) }));
    list.append(el('dt', { text: '人工依据' }), el('dd', { text: item.basis || '（未填写）' }));
    body.append(list);
    body.append(el('h5', { text: '模拟样例（不会读取真实文件）' }));
    body.append(el('pre', { class: 'rt-sample', text: formatSample(item.sample) }));
    details.append(body);
    card.append(details);
    return card;
  }

  function renderTemporarySection(pane, enabled) {
    const section = el('section', { class: 'rt-section rt-temp-section' });
    section.append(el('div', { class: 'rt-section-head' }, el('h4', { text: '临时用例（未纳入正式集）' }),
      el('span', { class: 'rt-muted rt-small', text: '试跑后保留评测快照，不进入正式集，不计正式成绩。' })));
    if (!state.temporaries.length) section.append(el('p', { class: 'rt-empty', text: '暂无临时用例' }));
    else {
      const list = el('div', { class: 'rt-temp-list' });
      state.temporaries.forEach(temp => {
        const card = el('article', { class: 'rt-temp-card', dataset: { tempId: temp.id } });
        const active = el('input', { type: 'checkbox', checked: temp.active !== false, disabled: !!state.busy, dataset: { tempCheck: temp.id }, 'aria-label': '纳入运行 · 临时用例 ' + temp.case.name });
        active.onchange = () => { temp.active = active.checked; state.runError = null; clearConfirm(); updateRunStatus(); };
        const title = el('label', { class: 'rt-case-title' }, active, el('strong', { text: temp.case.name }));
        const badges = el('span', { class: 'rt-badges' });
        badges.append(el('span', { class: 'rt-badge rt-badge-warn', text: '临时 · 未纳入正式集' }));
        if (state.ruleId !== 'NEW' && !(temp.case.expect && hasOwn(temp.case.expect, state.ruleId))) {
          badges.append(el('span', { class: 'rt-badge rt-badge-warn', text: '未包含 ' + state.ruleId + ' 的期望' }));
        }
        const actions = el('div', { class: 'rt-case-actions' });
        const edit = actionButton('编辑', () => { if (!state.busy) openEditor('temp-edit', null, temp.id); }, 'rt-link rt-small-btn');
        edit.disabled = !!state.busy;
        edit.setAttribute('aria-label', '编辑临时用例 ' + temp.case.name);
        const remove = actionButton('移除', () => {
          if (state.busy) return;
          state.temporaries = state.temporaries.filter(item => item.id !== temp.id);
          state.runError = null;
          clearConfirm();
          draw(false);
        }, 'rt-link rt-danger-link rt-small-btn');
        remove.disabled = !!state.busy;
        remove.setAttribute('aria-label', '移除临时用例 ' + temp.case.name);
        actions.append(edit, remove);
        card.append(el('div', { class: 'rt-case-head' }, title, badges, actions));
        card.append(el('p', { class: 'rt-case-meta', text: '期望：' + expectText(temp.case.expect) + ' · 依据：' + truncate(temp.case.basis, 60) }));
        const details = el('details', { class: 'rt-temp-details' });
        details.append(el('summary', { text: '展开临时用例详情' }));
        const body = el('div', { class: 'rt-case-detail-body' });
        const facts = el('dl', { class: 'rt-kv' });
        facts.append(el('dt', { text: '编号 / 修订' }), el('dd', { text: '临时用例 · 未纳入正式集，无正式编号与修订' }));
        facts.append(el('dt', { text: '期望' }), el('dd', { text: expectText(temp.case.expect) }));
        facts.append(el('dt', { text: '人工依据' }), el('dd', { text: temp.case.basis || '（未填写）' }));
        body.append(facts);
        body.append(el('h5', { text: '模拟样例（不会读取真实文件）' }));
        body.append(el('pre', { class: 'rt-sample', text: formatSample(temp.case.sample) }));
        details.append(body);
        card.append(details);
        list.append(card);
      });
      section.append(list);
    }
    const add = actionButton('添加临时用例', () => { if (!state.busy) openEditor('temp-add', null, null); });
    add.disabled = !!state.busy;
    section.append(el('div', { class: 'action-bar rt-section-actions' }, add));
    pane.append(section);
  }

  function candidateForRun() {
    const ruleId = state.ruleId;
    const isNew = ruleId === 'NEW';
    const base = findRule(ruleId);
    if (!state.candidateOn) {
      if (isNew) return { ok: false, error: '试跑新规则必须填写候选规则文字。' };
      return { ok: true, payload: null };
    }
    const chosen = normalizeScope(state.candidateScope);
    if (!chosen.length) return { ok: false, error: '候选适用范围至少选择一项；要沿用当前范围可取消候选对比。' };
    const rawText = state.candidateText;
    if (isNew) {
      if (!rawText.trim()) return { ok: false, error: '试跑新规则必须填写候选规则文字。' };
      return { ok: true, payload: { text: rawText, scope: chosen } };
    }
    if (!base) return { ok: false, error: '当前规则已不可评，不能对比候选。' };
    const baseText = String(base.text === undefined ? '' : base.text);
    const effectiveText = rawText.trim() === '' ? baseText : rawText;
    const textChanged = effectiveText !== baseText;
    const scopeChanged = !scopeSame(chosen, scopeOf(base));
    if (!textChanged && !scopeChanged) return { ok: false, error: '候选与当前规则完全相同，没有可比较的修改。' };
    const payload = {};
    if (textChanged) payload.text = effectiveText;
    if (scopeChanged) payload.scope = chosen;
    return { ok: true, payload: payload };
  }

  function showConfirm(planned) {
    const slot = root.querySelector('.rt-confirm-slot');
    if (!slot) return;
    clearConfirm();
    const host = el('div', { class: 'rt-confirm', role: 'region', 'aria-label': '运行确认' });
    host.append(el('p', { class: 'rt-confirm-title', text: '确认运行评测' }));
    host.append(el('p', { text: '正式用例 ' + planned.formalCount + ' 条、临时用例 ' + planned.tempCount + ' 条；' +
      (planned.candidate ? '含候选对比，两侧各运行一次。' : '仅运行当前策略。') + '最多 ' + planned.maxCalls + ' 次模型调用。' }));
    host.append(el('p', { class: 'rt-warning', text: '将使用已授权审查模型，可能产生 API 费用。确认后只运行这一次；失败后可用同一请求号重试，不会自动重试、循环或后台运行。' }));
    if (state.pendingRun && state.pendingRun.key === planned.key) {
      host.append(el('p', { class: 'rt-note', text: '上次相同条件的请求未完成，本次沿用同一请求号重试（同号去重）。' }));
    }
    host.append(el('div', { class: 'action-bar rt-confirm-actions' },
      actionButton('取消', () => { clearConfirm(); }),
      button('确认运行（最多 ' + planned.maxCalls + ' 次调用）', () => executeRun(planned), true)));
    slot.append(host);
    confirmNode = host;
    confirmPlan = planned;
  }

  function renderRunErrorBox() {
    const box = el('div', { class: 'rt-run-error', role: 'alert' });
    box.append(el('p', { text: state.runError.text }));
    if (state.runError.retryable && state.pendingRun) {
      const retry = actionButton('用同一请求号重试', () => {
        if (state.busy || !state.pendingRun) return;
        executeRun(state.pendingRun);
      }, 'rt-retry-button');
      retry.disabled = !!state.busy;
      box.append(retry);
    }
    return box;
  }

  function prepareRun() {
    if (state.busy) return;
    const ruleId = state.ruleId;
    const isNew = ruleId === 'NEW';
    if (!isNew && !findRule(ruleId)) {
      state.runError = { text: '当前规则已不可评，不能运行评测。', retryable: false };
      draw(false);
      return;
    }
    const candidateResult = candidateForRun();
    if (!candidateResult.ok) {
      state.runError = { text: candidateResult.error, retryable: false };
      draw(false);
      return;
    }
    const formalIds = selectedFormalIds();
    const tempCases = activeTempCases();
    if (!formalIds.length && !tempCases.length) {
      state.runError = { text: '请至少选择一条正式用例或添加一条已纳入运行的临时用例。', retryable: false };
      draw(false);
      return;
    }
    const candidate = candidateResult.payload;
    if (isNew && !candidate) {
      state.runError = { text: '试跑新规则必须填写候选规则文字。', retryable: false };
      draw(false);
      return;
    }
    const fields = { policy_rev: state.data.policy_rev, rule_id: ruleId };
    if (formalIds.length) fields.case_ids = formalIds;
    if (tempCases.length) fields.temporary = tempCases;
    if (candidate) fields.candidate = candidate;
    const key = stable(fields);
    let requestId;
    if (state.pendingRun && state.pendingRun.key === key) requestId = state.pendingRun.requestId;
    else requestId = newRequestId('eval');
    const body = Object.assign({ request_id: requestId }, fields);
    const planned = {
      key: key, requestId: requestId, body: body,
      reference: candidate ? { expectedRuleId: ruleId, expectedCandidate: candidate, label: '本次运行请求' } : null,
      maxCalls: (formalIds.length + tempCases.length) * (candidate ? 2 : 1),
      formalCount: formalIds.length, tempCount: tempCases.length, candidate: !!candidate,
    };
    state.runError = null;
    clearConfirm();
    showConfirm(planned);
  }

  async function executeRun(planned) {
    if (state.busy) return;
    const attempt = state.pendingRun && state.pendingRun.key === planned.key ? state.pendingRun : planned;
    state.pendingRun = attempt;
    state.busy = 'run';
    state.runError = null;
    state.actionError = null;
    clearConfirm();
    const runButtons = root.querySelectorAll('.rt-run-actions button');
    runButtons.forEach(node => { node.disabled = true; });
    const status = root.querySelector('.rt-run-status');
    if (status) status.textContent = '正在运行评测，请稍候…（不会自动重试）';
    try {
      const result = await api('/api/owner/autocheck/tests/evaluate', attempt.body);
      if (disposed) return;
      state.pendingRun = null;
      state.busy = '';
      state.runError = null;
      state.result = result;
      state.resultMode = 'live';
      state.view = 'result';
      state.tab = 'run';
      state.resultReference = attempt.reference || null;
      state.banner = null;
      let refreshError = null;
      try { await reloadData(); } catch (error) { refreshError = error; }
      if (disposed) return;
      if (refreshError) setBanner('评测已完成，但刷新用例、成绩或历史列表失败：' + String(refreshError.message || refreshError) + '。仍可查看本次结果。', 'warn');
      draw();
      const title = root.querySelector('.rt-result-title');
      if (title && typeof title.focus === 'function') title.focus();
    } catch (error) {
      if (disposed) return;
      state.busy = '';
      if (isConflictError(error)) {
        state.pendingRun = null;
        let refreshError = null;
        try { await reloadData(); } catch (failure) { refreshError = failure; }
        if (disposed) return;
        state.runError = { text: conflictText(error, '评测') + (refreshError ? '（刷新失败：' + String(refreshError.message || refreshError) + '）' : ''), retryable: false };
        state.view = 'main';
        state.tab = 'run';
        draw();
      } else {
        state.runError = {
          text: '评测未完成：' + String(error && error.message || error) + '。可点击“用同一请求号重试”原样重试；同号重试由服务去重，不会重复计费或重复生成评测。',
          retryable: true,
        };
        state.view = 'main';
        state.tab = 'run';
        draw();
      }
    }
  }

  function attemptRemove(caseData, fields) {
    if (state.busy) return;
    state.busy = 'decide';
    state.actionError = null;
    draw(false);
    submitDecide(fields, {
      success: (result, refreshed, refreshError) => {
        state.busy = '';
        state.confirmRemoveId = null;
        state.actionError = null;
        state.tab = 'run';
        state.view = 'main';
        let text = '已移除正式用例 ' + caseData.id + '（' + caseData.name + '）；旧评测仍保留为历史。';
        if (refreshError) text += ' 刷新列表失败：' + String(refreshError.message || refreshError);
        setBanner(text, 'success');
        draw();
      },
      error: error => {
        state.busy = '';
        state.confirmRemoveId = null;
        state.actionError = {
          text: '移除未完成：' + String(error && error.message || error) + '。可点击“用同一请求号重试”原样重试（同号去重，不会重复移除）。',
          retry: { kind: 'remove', fields: fields, caseData: caseData },
        };
        draw(false);
      },
      conflict: (error, refreshed, refreshError) => {
        state.busy = '';
        state.confirmRemoveId = null;
        state.actionError = null;
        setBanner(conflictText(error, '移除') + (refreshError ? '（刷新失败：' + String(refreshError.message || refreshError) + '）' : ''), 'error');
        state.tab = 'run';
        state.view = 'main';
        draw();
      },
    });
  }

  function renderActionError() {
    const box = el('div', { class: 'rt-run-error', role: 'alert' });
    box.append(el('p', { text: state.actionError.text }));
    if (state.actionError.retry && state.actionError.retry.kind === 'remove') {
      const retryInfo = state.actionError.retry;
      const retry = actionButton('用同一请求号重试', () => { if (state.busy) return; attemptRemove(retryInfo.caseData, retryInfo.fields); }, 'rt-retry-button');
      retry.disabled = !!state.busy;
      box.append(retry);
    }
    return box;
  }

  function renderRun(pane) {
    const ruleId = state.ruleId;
    const isNew = ruleId === 'NEW';
    const base = findRule(ruleId);
    const available = isNew || !!base;
    const choices = ruleChoices();
    const select = el('select', { 'aria-label': '测试规则', disabled: !!state.busy });
    choices.forEach(choice => {
      let label;
      if (choice.id === 'NEW') label = '试跑新规则（不保存）';
      else label = choice.id + (choice.available ? '' : '（不可评）') + ' · ' + (truncate(choice.text, 32) || '（无规则文字）');
      select.add(new Option(label, choice.id));
    });
    select.value = ruleId;
    select.onchange = () => { if (state.busy) { select.value = ruleId; return; } changeRule(select.value); };
    pane.append(el('div', { class: 'rt-rule-bar' },
      el('label', { class: 'rt-inline-field rt-rule-select' }, el('span', { text: '当前规则' }), select)));
    if (state.actionError) pane.append(renderActionError());
    if (!available) {
      pane.append(el('div', { class: 'rt-warning', role: 'note', text: '规则 ' + ruleId + ' 当前已停用、删除或不可见。绑定仍然保留，相关用例标为不可评，不会被当作范围排除；不能为这条规则运行评测。请先处理规则（启用、恢复或重新保存）后再回来。' }));
      renderFormalSection(pane, false);
      return;
    }
    if (isNew) {
      state.candidateOn = true;
      pane.append(el('p', { class: 'rt-note', text: '新规则试跑只使用临时用例，不保存规则、不产生正式用例，也没有旧基线；不能把缺少基线算作改善。' }));
    }
    renderFormalSection(pane, true);
    renderTemporarySection(pane, true);
    renderCandidateSection(pane, base, isNew);
    if (state.runError) pane.append(renderRunErrorBox());
    const status = el('p', { class: 'rt-run-status', role: 'status' });
    const actions = el('div', { class: 'action-bar rt-run-actions' }, button('运行评测…', () => prepareRun(), true));
    pane.append(el('div', { class: 'rt-run-footer' }, status, actions, el('div', { class: 'rt-confirm-slot' })));
    updateRunStatus();
  }

  function outcomeText(value) {
    if (value === undefined || value === null || value === '') return '未运行';
    return outcomeLabel(value);
  }

  function sideHitRules(side) {
    const ids = [];
    (side && Array.isArray(side.issues) ? side.issues : []).forEach(issue => {
      const id = issue && issue.rule_id ? String(issue.rule_id) : '';
      if (id && ids.indexOf(id) === -1) ids.push(id);
    });
    return ids;
  }

  function renderStatsTable(container, cols) {
    const scroll = el('div', { class: 'rt-table-scroll' });
    const table = el('table', { class: 'compact rt-stats' });
    const thead = el('thead');
    const headRow = el('tr');
    headRow.append(el('th', { scope: 'col', text: '指标' }));
    cols.forEach(col => headRow.append(el('th', { scope: 'col', text: col.label })));
    thead.append(headRow);
    const tbody = el('tbody');
    const metricNames = [
      ['符合预期（正确 / 有效分母）', stats => ratioText(stats)],
      ['误判（预期放过却命中）', stats => String(Number(stats.false_positive) || 0)],
      ['漏判（预期命中却放过）', stats => String(Number(stats.false_negative) || 0)],
      ['范围偏差', stats => String(Number(stats.scope_mismatch) || 0)],
      ['执行错误（不计入正确率）', stats => String(Number(stats.errors) || 0)],
    ];
    metricNames.forEach(pair => {
      const tr = el('tr');
      tr.append(el('th', { scope: 'row', text: pair[0] }));
      cols.forEach(col => tr.append(el('td', { text: pair[1](col.stats || {}) })));
      tbody.append(tr);
    });
    table.append(thead, tbody);
    scroll.append(table);
    container.append(scroll);
    container.append(el('p', { class: 'rt-note', text: '正确率只以有效断言为分母；执行错误不计入正确率。' }));
    if (cols.some(col => !(Number(col.stats && col.stats.total) > 0))) {
      container.append(el('p', { class: 'rt-note', text: '存在 0/0 的分母：没有可计分断言，不按满分处理。' }));
    }
  }

  function renderSide(label, side, res) {
    const box = el('div', { class: 'rt-side' });
    box.append(el('h5', { text: label }));
    if (!side) {
      const emptyText = label === '当前策略（基线）' && res.rule_id === 'NEW'
        ? '无旧基线（新规则试跑）。'
        : '该侧没有结果（不可评或未运行）。';
      box.append(el('p', { class: 'rt-empty', text: emptyText }));
      return box;
    }
    const list = el('dl', { class: 'rt-kv' });
    const scopes = Array.isArray(side.scopes) && side.scopes.length ? side.scopes.join('、') : '未提供';
    const applied = Array.isArray(side.applied) && side.applied.length ? side.applied.join('、') : '无';
    const hits = sideHitRules(side);
    const issues = Array.isArray(side.issues) ? side.issues : [];
    const hitText = hits.length ? hits.join('、') : (side.error ? '无（执行错误）' : '无');
    list.append(el('dt', { text: '实际范围' }), el('dd', { text: scopes }));
    list.append(el('dt', { text: '参与规则' }), el('dd', { text: applied }));
    list.append(el('dt', { text: '命中规则' }), el('dd', { text: hitText }));
    list.append(el('dt', { text: '耗时' }), el('dd', { text: typeof side.elapsed_ms === 'number' && Number.isFinite(side.elapsed_ms) ? String(side.elapsed_ms) + ' 毫秒' : '未知' }));
    list.append(el('dt', { text: 'Token' }), el('dd', { text: formatUsage(side.usage) }));
    if (side.error !== undefined && side.error !== null && side.error !== '') {
      list.append(el('dt', { text: '执行错误' }), el('dd', { class: 'rt-error', text: String(side.error) }));
    }
    box.append(list);
    box.append(el('h6', { class: 'rt-side-sub', text: '命中与说明' }));
    if (issues.length) {
      const issueList = el('ul', { class: 'rt-issues' });
      issues.forEach(issue => {
        const item = el('li');
        const rule = issue && issue.rule_id ? String(issue.rule_id) : '规则';
        const field = issue && issue.field ? String(issue.field) : '字段';
        const reason = issue && issue.reason ? String(issue.reason) : '（未提供原因）';
        item.append(el('strong', { text: rule }), ' · ' + field + '：' + reason + (issue && issue.suggestion ? '；建议：' + String(issue.suggestion) : ''));
        issueList.append(item);
      });
      box.append(issueList);
    } else {
      box.append(el('p', { class: 'rt-muted rt-small', text: side.error ? '无命中记录。' : '无命中记录（放行）。' }));
    }
    return box;
  }

  function renderAssertion(item, res, groupKey) {
    const row = item.row;
    const assertion = item.assertion || {};
    const change = item.change;
    const details = el('details', { class: 'rt-assertion', dataset: { change: change } });
    const summary = el('summary');
    summary.append(el('span', { class: 'rt-change-pill rt-change-' + (CHANGE_CLASS[change] || 'other'), text: change }));
    summary.append(el('span', { class: 'rt-assert-rule', text: assertion.rule_id || '规则' }));
    summary.append(el('span', { class: 'rt-assert-name', text: row.case && row.case.name || '（未命名）' }));
    summary.append(el('span', { class: 'rt-assert-outcome', text: (EXPECT_LABELS[assertion.expected] || assertion.expected || '未设置期望') + ' · ' + outcomeText(assertion.before) + ' → ' + outcomeText(assertion.after) }));
    if (assertion.counted === false) summary.append(el('span', { class: 'rt-badge', text: '不计分' }));
    details.append(summary);

    const body = el('div', { class: 'rt-detail' });
    if (row.shared === true) body.append(el('p', { class: 'rt-note', text: '两侧输入一致，共用同一次调用结果。' }));
    const caseData = row.case || {};
    const isFormal = !!(caseData.id && groupKey !== 'temporary');
    const versionText = isFormal ? (caseData.id + ' · 修订 ' + (caseData.rev === undefined ? '未知' : caseData.rev)) : '临时用例 · 未纳入正式集（不计正式成绩）';
    const kv = el('dl', { class: 'rt-kv' });
    kv.append(el('dt', { text: '用例' }), el('dd', { text: caseData.name || '（未命名）' }));
    kv.append(el('dt', { text: '版本' }), el('dd', { text: versionText }));
    kv.append(el('dt', { text: '记录分组' }), el('dd', { text: groupKey === 'temporary' ? '临时用例（未纳入正式集）' : '正式用例' }));
    kv.append(el('dt', { text: '断言规则' }), el('dd', { text: assertion.rule_id || '未提供' }));
    kv.append(el('dt', { text: '期望' }), el('dd', { text: EXPECT_LABELS[assertion.expected] || assertion.expected || '未设置期望' }));
    kv.append(el('dt', { text: '当前 → 候选' }), el('dd', { text: outcomeText(assertion.before) + ' → ' + outcomeText(assertion.after) }));
    kv.append(el('dt', { text: '变化' }), el('dd', { text: change }));
    kv.append(el('dt', { text: '计分' }), el('dd', { text: assertion.counted === false ? '不计入正确率' : '计入正确率' }));
    body.append(kv);

    body.append(el('h5', { text: '测试输入（模拟样例）' }));
    body.append(el('pre', { class: 'rt-sample', text: formatSample(caseData.sample) }));
    body.append(el('h5', { text: '人工依据' }));
    body.append(el('p', { class: 'rt-pre', text: caseData.basis || '（未填写）' }));
    body.append(el('h5', { text: '期望' }));
    body.append(el('p', { class: 'rt-pre', text: expectText(caseData.expect || {}) }));

    body.append(el('h5', { text: '两侧结果与命中规则' }));
    const sides = el('div', { class: 'rt-sides' });
    sides.append(renderSide('当前策略（基线）', row.baseline || null, res));
    if (res.candidate || row.candidate) sides.append(renderSide('候选规则', row.candidate || null, res));
    body.append(sides);

    body.append(el('h5', { text: '该样例的全部断言' }));
    const scroll = el('div', { class: 'rt-table-scroll' });
    const table = el('table', { class: 'compact rt-mini' });
    const thead = el('thead');
    const headRow = el('tr');
    ['规则', '期望', '当前', '候选', '变化', '计分'].forEach(label => headRow.append(el('th', { scope: 'col', text: label })));
    thead.append(headRow);
    const tbody = el('tbody');
    (Array.isArray(row.assertions) ? row.assertions : []).forEach(other => {
      const tr = el('tr');
      tr.append(el('td', { text: other.rule_id || '—' }));
      tr.append(el('td', { text: EXPECT_LABELS[other.expected] || other.expected || '未设置' }));
      tr.append(el('td', { text: outcomeText(other.before) }));
      tr.append(el('td', { text: outcomeText(other.after) }));
      tr.append(el('td', { text: other.change || '—' }));
      tr.append(el('td', { text: other.counted === false ? '不计入' : '计入' }));
      tbody.append(tr);
    });
    table.append(thead, tbody);
    scroll.append(table);
    body.append(scroll);
    details.append(body);
    return details;
  }

  function renderResultGroup(container, groupKey, label, group, res) {
    const section = el('section', { class: 'rt-group', dataset: { group: groupKey } });
    const rows = group && Array.isArray(group.rows) ? group.rows : [];
    const caseCount = group && group.cases !== undefined ? Number(group.cases) || 0 : rows.length;
    const assertions = [];
    rows.forEach(row => { (Array.isArray(row.assertions) ? row.assertions : []).forEach(assertion => assertions.push(assertion)); });
    const counted = assertions.filter(assertion => assertion.counted).length;
    const head = el('div', { class: 'rt-group-head' });
    head.append(el('h4', { text: label }));
    head.append(el('p', { class: 'rt-group-count', text: '样例 ' + caseCount + ' 条 · 断言 ' + assertions.length + ' 条' +
      (counted !== assertions.length ? '（计分 ' + counted + ' 条）' : '') + ' · 实际调用 ' + (group && group.calls !== undefined ? group.calls : 0) + ' 次' }));
    section.append(head);
    if (!group || caseCount === 0 || !rows.length) {
      section.append(el('p', { class: 'rt-empty', text: groupKey === 'formal' ? '暂无正式用例' : '暂无临时用例' }));
      if (group && (group.baseline || (res.candidate && group.candidate))) {
        const cols = [];
        if (group.baseline) cols.push({ label: '当前策略（基线）', stats: group.baseline });
        if (res.candidate && group.candidate) cols.push({ label: res.rule_id === 'NEW' ? '试跑结果（无旧基线）' : '候选规则', stats: group.candidate });
        if (cols.length) renderStatsTable(section, cols);
      }
      container.append(section);
      return;
    }
    if (group && (caseCount > 0 || assertions.length > 0) && counted === 0) {
      section.append(el('p', { class: 'rt-note', text: '本组没有可计分断言（计分 0 条），不按满分处理。' }));
    }
    const cols = [];
    if (group.baseline) cols.push({ label: '当前策略（基线）', stats: group.baseline });
    if (res.candidate && group.candidate) cols.push({ label: res.rule_id === 'NEW' ? '试跑结果（无旧基线）' : '候选规则', stats: group.candidate });
    if (cols.length) renderStatsTable(section, cols);

    const tagged = [];
    rows.forEach(row => {
      (Array.isArray(row.assertions) ? row.assertions : []).forEach(assertion => {
        const raw = assertion && assertion.change;
        const change = CHANGE_ORDER.indexOf(raw) !== -1 ? raw : '其他变化';
        tagged.push({ row: row, assertion: assertion, change: change });
      });
    });
    const summary = el('div', { class: 'rt-change-summary', role: 'list', 'aria-label': '断言变化汇总' });
    CHANGE_ORDER.forEach(change => {
      const count = tagged.filter(item => item.change === change).length;
      summary.append(el('span', { class: 'rt-change-chip rt-change-' + (CHANGE_CLASS[change] || 'other'), role: 'listitem', dataset: { change: change }, text: change + ' ' + count }));
    });
    section.append(summary);
    if (!tagged.length) {
      section.append(el('p', { class: 'rt-empty', text: '暂无可显示的断言变化。' }));
    } else {
      CHANGE_ORDER.forEach(change => {
        const items = tagged.filter(item => item.change === change);
        if (!items.length) return;
        const category = el('section', { class: 'rt-category', dataset: { change: change } });
        const heading = el('h4', { class: 'rt-change-heading' });
        heading.append(document.createTextNode(change + ' '), el('span', { class: 'rt-count', text: String(items.length) }));
        category.append(heading);
        items.forEach(item => category.append(renderAssertion(item, res, groupKey)));
        section.append(category);
      });
    }
    container.append(section);
  }

  function candidateMismatchMessages(res, expected, expectedRuleId, label) {
    const mismatches = [];
    const candidate = res.candidate;
    if (!candidate) {
      mismatches.push('结果中没有候选版本，无法为本次' + label + '背书。');
      return mismatches;
    }
    const actualRuleId = (res.rule_id !== undefined && res.rule_id !== null && res.rule_id !== '') ? res.rule_id : ((candidate.id !== undefined && candidate.id !== null && candidate.id !== '') ? candidate.id : (expectedRuleId === 'NEW' ? 'NEW' : null));
    if (expectedRuleId !== undefined && String(actualRuleId === null ? '' : actualRuleId) !== String(expectedRuleId)) {
      mismatches.push('评测针对的规则是 ' + (actualRuleId === null ? '未知' : actualRuleId) + '，而当前' + label + '针对 ' + expectedRuleId + '；旧结果不能为这次修改背书。');
      return mismatches;
    }
    const base = (Array.isArray(res.rules) ? res.rules : []).find(item => item.id === expectedRuleId) || null;
    const expectedText = typeof expected.text === 'string' && expected.text !== '' ? expected.text : (base ? String(base.text || '') : '');
    const actualText = typeof candidate.text === 'string' && candidate.text !== '' ? candidate.text : (base ? String(base.text || '') : '');
    if (String(actualText) !== String(expectedText)) {
      mismatches.push('评测中的候选规则文字与当前' + label + '不同；旧结果不能为这次修改背书。');
      return mismatches;
    }
    const expectedScope = expected.scope ? normalizeScope(expected.scope) : (base ? scopeOf(base) : allScopes());
    const actualScope = scopeOf(candidate);
    if (!scopeSame(expectedScope, actualScope)) {
      mismatches.push('评测中的候选适用范围与当前' + label + '不同；旧结果不能为这次修改背书。');
    }
    return mismatches;
  }

  function renderResult(pane, readOnly) {
    const res = state.result;
    if (!res) {
      pane.append(el('p', { class: 'rt-empty', text: '没有可显示的评测。' }));
      return;
    }
    const isNew = res.rule_id === 'NEW';
    const head = el('div', { class: 'rt-result-head' });
    const back = actionButton(readOnly ? '返回评测历史' : '返回用例与运行', () => {
      if (state.busy) return;
      state.view = 'main';
      state.result = null;
      state.resultReference = null;
      state.tab = readOnly ? 'history' : 'run';
      draw();
    });
    back.disabled = !!state.busy;
    let kind = '评测结果';
    if (res.candidate) kind = isNew ? '新规则试跑对比（无旧基线）' : '当前策略与候选对比';
    const titleText = (res.id || '评测') + ' · ' + kind + (readOnly ? ' · 历史只读' : '');
    head.append(back, el('h3', { class: 'rt-result-title', tabindex: '-1', text: titleText }));
    const box = el('div', { class: 'rt-result', dataset: { evaluationId: res.id || '' } });
    box.append(head);
    const meta = el('div', { class: 'rt-result-meta' });
    meta.append(el('span', { text: formatTime(res.at) }));
    meta.append(el('span', { text: '模型 ' + (res.model ? res.model : '未知') }));
    meta.append(el('span', { text: '评测逻辑 v' + (res.logic !== undefined ? res.logic : '?') }));
    meta.append(el('span', { text: '策略 v' + (res.policy_rev !== undefined ? res.policy_rev : '?') }));
    meta.append(el('span', { text: '实际调用 ' + (res.calls !== undefined ? res.calls : '?') + ' 次' }));
    meta.append(el('span', { class: 'rt-badge ' + (res.current === false ? 'rt-badge-error' : (res.current === true ? 'rt-badge-ok' : '')), text: res.current === false ? '已失效' : (res.current === true ? '当前有效' : '有效性未知') }));
    if (readOnly) meta.append(el('span', { class: 'rt-badge', text: '只读回看' }));
    box.append(meta);

    if (readOnly) {
      box.append(el('div', { class: 'rt-readonly-banner', role: 'note', text: '历史评测 · ' + (res.id || '') + ' · 只读回看：不会重新调用模型，也不会更改成绩或用例；不提供重跑，如需复测请回到用例页新建运行。' }));
    }
    if (res.current === false) {
      box.append(el('div', { class: 'rt-mismatch', role: 'alert', text: '旧评测已失效：基准策略、正式用例或配置已变化。该结果仅供只读回看，不能代表当前规则、当前用例或当前成绩。' }));
    }
    if (res.policy_rev !== undefined && state.data.policy_rev !== undefined && String(res.policy_rev) !== String(state.data.policy_rev)) {
      box.append(el('div', { class: 'rt-warning', role: 'note', text: '评测基准策略版本为 v' + res.policy_rev + '，当前策略为 v' + state.data.policy_rev + '；结果可能已过时。' }));
    }
    if (res.rule_id && res.rule_id !== 'NEW' && !findRule(res.rule_id)) {
      box.append(el('div', { class: 'rt-warning', role: 'note', text: '关联规则 ' + res.rule_id + ' 当前已停用或不可见；绑定保留但不可评，不能用此结果代表当前规则。' }));
    }
    const formalGroup = res.groups && res.groups.formal ? res.groups.formal : null;
    if (res.rule_id && res.rule_id !== 'NEW' && formalGroup && (Number(formalGroup.cases) || 0) > 0) {
      const ran = new Set((Array.isArray(formalGroup.rows) ? formalGroup.rows : []).map(row => row.case && row.case.id).filter(Boolean));
      const missing = casesFor(res.rule_id).filter(item => !ran.has(item.id));
      if (missing.length) {
        box.append(el('div', { class: 'rt-warning', role: 'note', text: '本次只运行了部分正式用例（未包含 ' + missing.map(item => item.id + ' ' + item.name).join('、') + '，共缺 ' + missing.length + ' 条）；不代表该规则完整正式成绩，也不是范围排除。' }));
      }
    }
    const tempGroup = res.groups && res.groups.temporary ? res.groups.temporary : null;
    if (tempGroup && ((Number(tempGroup.cases) || 0) > 0 || (Array.isArray(tempGroup.rows) && tempGroup.rows.length > 0))) {
      box.append(el('p', { class: 'rt-note', text: '本次包含临时用例（未纳入正式集）；本轮不更新规则行成绩。' }));
    }
    if (isNew) box.append(el('p', { class: 'rt-note', text: '新规则试跑没有旧基线，只展示试跑结果，不能计算改善或退化。' }));

    if (res.candidate) {
      const trial = el('section', { class: 'rt-candidate-diff' });
      trial.append(el('h4', { text: isNew ? '候选新规则（试跑，不保存）' : '本次对比的规则修改' }));
      const baseRule = !isNew && res.rule_id ? ((Array.isArray(res.rules) ? res.rules : []).find(item => item.id === res.rule_id) || null) : null;
      if (!isNew) {
        if (baseRule) {
          const grid = el('div', { class: 'rt-diff-grid' });
          const left = el('div', { class: 'rt-diff-card' });
          left.append(el('h5', { text: '当前规则（基线） · ' + baseRule.id }));
          left.append(el('pre', { class: 'rt-pre', text: baseRule.text || '（空）' }));
          left.append(el('p', { class: 'rt-muted rt-small', text: '当前范围：' + (baseRule.scope ? scopeOf(baseRule).join('、') : '全部') }));
          const right = el('div', { class: 'rt-diff-card' });
          right.append(el('h5', { text: '候选规则' }));
          right.append(el('pre', { class: 'rt-pre', text: res.candidate.text !== undefined ? String(res.candidate.text) : '（未提供，沿用基线）' }));
          right.append(el('p', { class: 'rt-muted rt-small', text: '候选范围：' + (res.candidate.scope ? normalizeScope(res.candidate.scope).join('、') : '全部') }));
          grid.append(left, right);
          trial.append(grid);
          const baseScope = scopeOf(baseRule);
          const candScope = scopeOf(res.candidate);
          trial.append(el('p', { class: 'rt-note', text: scopeSame(baseScope, candScope)
            ? '实际范围对比：（未变）'
            : '实际范围对比：新增 ' + (candScope.filter(v=>!baseScope.includes(v)).join('、') || '无') +
              '，移除 ' + (baseScope.filter(v=>!candScope.includes(v)).join('、') || '无') }));
        } else {
          trial.append(el('pre', { class: 'rt-pre', text: res.candidate.text !== undefined ? String(res.candidate.text) : '（未提供候选文字）' }));
          trial.append(el('p', { class: 'rt-note', text: '未找到结果中的基线规则原文，无法展示左右原文；下方结果与统计仍按服务返回展示。' }));
        }
      } else {
        trial.append(el('p', { class: 'rt-muted rt-small', text: '候选规则文字' }));
        trial.append(el('pre', { class: 'rt-pre', text: res.candidate.text !== undefined ? String(res.candidate.text) : '（未提供）' }));
        trial.append(el('p', { class: 'rt-muted rt-small', text: '候选范围：' + (res.candidate.scope ? normalizeScope(res.candidate.scope).join('、') : '全部') }));
        trial.append(el('p', { class: 'rt-note', text: '新规则没有旧基线，只展示试跑结果，不计算改善或退化。' }));
      }
      box.append(trial);
    }

    const reference = state.resultReference;
    if (reference && Array.isArray(reference.alternatives) && reference.alternatives.length) {
      const label = reference.label || '建议';
      let messages = [];
      if (!res.candidate) {
        messages = ['结果中没有候选版本，无法为本次' + label + '背书。'];
      } else {
        let matched = false;
        let singleAttempt = null;
        reference.alternatives.forEach(alternative => {
          if (matched) return;
          const attempt = candidateMismatchMessages(res, alternative.expectedCandidate || {}, alternative.expectedRuleId, label);
          if (!attempt.length) { matched = true; return; }
          if (!singleAttempt) singleAttempt = attempt;
        });
        if (!matched) {
          messages = reference.alternatives.length === 1
            ? (singleAttempt || [])
            : ['评测中的候选内容与当前' + label + '的任何一项建议都不同；旧结果不能为这次修改背书。'];
        }
      }
      messages.forEach(message => box.append(el('div', { class: 'rt-mismatch', role: 'alert', dataset: { mismatch: '1' }, text: '不匹配：' + message })));
    }

    if (readOnly && res.candidate) {
      if (isNew) {
        box.append(el('p', { class: 'rt-note', text: '新规则试跑没有旧基线；此历史结果不会为任何当前草稿或新候选背书。' }));
      } else {
        const currentRule = findRule(res.rule_id);
        const baseRule = (Array.isArray(res.rules) ? res.rules : []).find(item => item.id === res.rule_id) || null;
        const resultText = typeof res.candidate.text === 'string' && res.candidate.text !== '' ? res.candidate.text : (baseRule ? String(baseRule.text || '') : '');
        const resultScope = scopeOf(res.candidate);
        const sameText = !!currentRule && String(currentRule.text || '') === String(resultText);
        const sameScope = !!currentRule && scopeSame(scopeOf(currentRule), resultScope);
        if (sameText && sameScope) box.append(el('p', { class: 'rt-note', text: '此历史评测比较的候选内容与当前已保存规则一致；历史只读，仍需重新运行才能反映当前正式集。' }));
        else box.append(el('div', { class: 'rt-warning', role: 'note', text: '此历史评测比较的候选内容与当前已保存规则不同；旧结果不能为当前草稿、当前规则或新候选背书。' }));
      }
    }

    const groupsBox = el('div', { class: 'rt-groups' });
    renderResultGroup(groupsBox, 'formal', '正式用例', formalGroup, res);
    if (tempGroup && ((Number(tempGroup.cases) || 0) > 0 || (Array.isArray(tempGroup.rows) && tempGroup.rows.length > 0))) {
      renderResultGroup(groupsBox, 'temporary', '临时用例（未纳入正式集）', tempGroup, res);
    }
    box.append(groupsBox);
    pane.append(box);
  }

  boot();
  return panel.el;
}
