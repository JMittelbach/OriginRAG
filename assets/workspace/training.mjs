import {requestJSON} from './request.mjs';

const $ = id => document.getElementById(id);
const locationParams = new URLSearchParams(location.search);
const tabsList = [['sources', 'Sources'], ['examples', 'Examples'], ['prepare', 'Prepare'], ['training', 'Training'], ['evaluation', 'Evaluation']];
let state, project, selected = locationParams.get('project'), tab = locationParams.get('tab') || 'sources', polling;
if (!tabsList.some(([id]) => id === tab)) tab = 'sources';
let preparation;
let loadVersion = 0;
const el = (tag, text, cls) => { const n = document.createElement(tag); if (text !== undefined) n.textContent = text; if (cls) n.className = cls; return n; };
const notice = (text, error = false) => { $('trainingNotice').textContent = text; $('trainingNotice').className = error ? 'training-error' : ''; };
function button(label, action, cls, enabled = () => true) {
  const b = el('button', label, cls); b.type = 'button';
  b.onclick = async () => {
    if (b.disabled) return; b.disabled = true;
    try { await action(); } catch (e) { notice(e.message, true); }
    finally { b.disabled = !enabled(); }
  }; return b;
}
let fieldNumber = 0;
function field(label, control) {
  const n = el('div', undefined, 'training-field'), caption = el('label', label);
  control.id ||= `training-field-${++fieldNumber}`; caption.htmlFor = control.id;
  n.append(caption, control); return n;
}
function input(type = 'text', value = '') { const n = el('input'); n.type = type; n.value = value; return n; }
function area(value = '') { const n = el('textarea'); n.value = value; return n; }
function choose(items, value) { const s = el('select'); for (const [id, label] of items) { const o = el('option', label); o.value = id; s.append(o); } if (value !== undefined) s.value = value; return s; }
function check(label) { const wrapper = el('label'), box = input('checkbox'); wrapper.append(box, el('span', label)); return {wrapper, box}; }
async function api(query = '', payload) {
  const headers = {};
  if (state?.local_token) headers['X-OriginRAG-Local-Token'] = state.local_token;
  const csrf = document.cookie.split('; ').find(v => v.startsWith('pfempire_csrf='))?.split('=')[1];
  if (csrf) headers['X-CSRF-Token'] = decodeURIComponent(csrf);
  return requestJSON('/api/training' + query, {payload, headers, timeout: payload?.action === 'probe' || payload?.action === 'start' ? 45000 : 30000});
}
async function change(action, extra = {}) {
  const projectId = selected;
  const result = await api('', {action, project_id: projectId, revision: project?.revision, ...extra});
  if (selected !== projectId) return result;
  if (result.project_id) selected = result.project_id;
  await load(); return result;
}
async function load() {
  const version = ++loadVersion;
  const response = await api(selected ? '?project=' + encodeURIComponent(selected) : '');
  if (version !== loadVersion) return;
  state = response; project = state.project;
  preparation = null;
  updateLocation();
  render(); schedulePoll();
}
function updateLocation() {
  if (selected) history.replaceState(null, '', '/training?' + new URLSearchParams({project: selected, tab}));
}
function switchTab(id) { tab = id; updateLocation(); render(); }
function schedulePoll() {
  clearTimeout(polling);
  if (!project?.runs.some(r => ['queued', 'running', 'loading', 'evaluating'].includes(r.progress.state))) return;
  polling = setTimeout(async () => {
    try {
      if (!document.hidden && !$('trainingDialog').open) {
        const response = await api('?project=' + selected);
        if (response.project?.id === project?.id) {
          project.runs = response.project.runs;
          if (tab === 'training') renderRuns();
        }
      }
    } catch (e) { notice(e.message, true); }
    schedulePoll();
  }, 2500);
}
function openDialog(title, build) {
  const content = $('trainingDialogContent'); content.replaceChildren(el('h2', title));
  const error = el('p'); error.setAttribute('role', 'alert');
  build(content, error); content.append(error); $('trainingDialog').showModal();
}
$('closeTrainingDialog').onclick = () => $('trainingDialog').close();
$('newTraining').onclick = () => openDialog('New training project', (content, error) => {
  const name = input(); name.maxLength = 120;
  const form = el('form'); form.append(field('Name', name));
  const submit = el('button', 'Create', 'primary'); submit.type = 'submit'; form.append(submit);
  form.onsubmit = async e => {
    e.preventDefault(); submit.disabled = true;
    try { await change('create', {name: name.value}); $('trainingDialog').close(); }
    catch (e) { error.textContent = e.message; } finally { submit.disabled = false; }
  }; content.append(form); name.focus();
});
function render() {
  const projects = $('trainingProjects'); projects.replaceChildren();
  for (const p of state.projects) {
    const b = button(p.name, async () => { selected = p.id; await load(); }, 'training-project');
    b.setAttribute('aria-pressed', String(p.id === selected)); projects.append(b);
  }
  if (!project) return;
  const main = $('trainingMain'); main.replaceChildren(el('h2', project.name));
  const summary = el('p', `${project.sources.length} papers · ${project.examples.filter(e => e.reviewed_by).length}/${project.examples.length} examples reviewed · ${project.snapshots.length} frozen versions`, 'muted');
  main.append(summary);
  const tabs = el('div', undefined, 'training-tabs'); tabs.setAttribute('role', 'tablist'); tabs.setAttribute('aria-label', 'Training workflow');
  for (const [id, name] of tabsList) {
    const b = button(name, () => switchTab(id)); b.setAttribute('role', 'tab');
    b.id = 'training-tab-' + id; b.setAttribute('aria-controls', 'trainingPanel'); b.tabIndex = tab === id ? 0 : -1;
    b.setAttribute('aria-selected', String(tab === id)); tabs.append(b);
  }
  tabs.onkeydown = e => {
    const index = tabsList.findIndex(([id]) => id === tab);
    const next = e.key === 'ArrowRight' ? (index + 1) % tabsList.length : e.key === 'ArrowLeft' ? (index + tabsList.length - 1) % tabsList.length : e.key === 'Home' ? 0 : e.key === 'End' ? tabsList.length - 1 : -1;
    if (next < 0) return; e.preventDefault(); switchTab(tabsList[next][0]); $('training-tab-' + tab).focus();
  };
  const panel = el('div'); panel.id = 'trainingPanel'; panel.setAttribute('role', 'tabpanel'); panel.setAttribute('aria-labelledby', 'training-tab-' + tab); main.append(tabs, panel);
  ({sources: renderSources, examples: renderExamples, prepare: renderPreparation, training: renderTraining, evaluation: renderEvaluation})[tab](panel);
}
function renderSources(panel) {
  panel.append(el('p', 'Add papers from your library. Verify the PDF identity and group reports from the same study or cohort together.', 'muted'));
  const search = input('search'); search.placeholder = 'Search your library…'; search.setAttribute('aria-label', 'Search library for training');
  const results = el('ul', undefined, 'training-list'), selectedPapers = new Set(); let serial = 0, timer, offset = 0, visible = [], total = 0;
  const topic = choose([['', 'All categories']]); topic.setAttribute('aria-label', 'Paper category');
  const add = button('Add selected papers', async () => { await change('add_sources', {paper_ids: [...selectedPapers]}); notice('Sources copied. Original PDFs are unchanged.'); });
  add.disabled = true;
  const searchStatus = el('small'), selectionStatus = el('small'); searchStatus.setAttribute('role', 'status');
  const syncSelection = () => { add.disabled = !selectedPapers.size; selectionStatus.textContent = `${selectedPapers.size} selected · up to 100 per import`; };
  const previous = button('Previous results', () => { offset = Math.max(0, offset - 60); return find(); }, '', () => offset > 0); previous.disabled = true;
  const next = button('Next results', () => { offset += 60; return find(); }, '', () => offset + visible.length < total); next.disabled = true;
  const pickVisible = button('Select these results', () => {
    for (const row of visible) { if (selectedPapers.size >= 100) break; if (!project.sources.some(s => s.paper_id === row.paper_id)) selectedPapers.add(row.paper_id); }
    drawResults(); syncSelection();
  });
  const drawResults = () => {
    results.replaceChildren();
    for (const row of visible) {
      const item = el('li'), pick = check(row.title);
      pick.box.disabled = project.sources.some(s => s.paper_id === row.paper_id);
      pick.box.checked = selectedPapers.has(row.paper_id);
      pick.box.onchange = () => {
        if (pick.box.checked && selectedPapers.size >= 100) { pick.box.checked = false; notice('Import these 100 papers before choosing more.'); return; }
        if (pick.box.checked) selectedPapers.add(row.paper_id); else selectedPapers.delete(row.paper_id);
        syncSelection();
      };
      item.append(pick.wrapper, el('small', [row.author, row.year].filter(Boolean).join(' · '))); results.append(item);
    }
  };
  const find = async () => {
    const seq = ++serial;
    try {
      const found = await api('?' + new URLSearchParams({catalogue: search.value, topic: topic.value, offset}));
      if (seq !== serial || !panel.isConnected) return;
      visible = found.items;
      total = found.total;
      const currentTopic = topic.value;
      topic.replaceChildren(...choose([['', 'All categories'], ...found.topics.map(t => [t, t])]).children); topic.value = currentTopic;
      searchStatus.textContent = found.total ? `${offset + 1}–${offset + found.items.length} of ${found.total} papers` : 'No matching papers.';
      previous.disabled = offset === 0; next.disabled = offset + found.items.length >= found.total;
      drawResults(); syncSelection();
    } catch (e) { if (seq === serial) notice(e.message, true); }
  };
  search.oninput = () => { clearTimeout(timer); ++serial; offset = 0; timer = setTimeout(find, 250); };
  topic.onchange = () => { clearTimeout(timer); offset = 0; find(); };
  const paging = el('div', undefined, 'training-row'); paging.append(previous, next);
  const selection = el('div', undefined, 'training-row'); selection.append(pickVisible, button('Clear selection', () => { selectedPapers.clear(); drawResults(); syncSelection(); }), selectionStatus, add);
  const picker = el('details'), summary = el('summary', 'Choose papers'); picker.append(summary, topic, search, searchStatus, results, paging, selection);
  picker.ontoggle = () => { if (picker.open && !results.children.length) find(); };
  panel.append(picker, el('h3', `${project.sources.length} project sources`));
  const list = el('ul', undefined, 'training-list');
  for (const source of project.sources) {
    const row = el('li'), heading = el('div', undefined, 'training-row');
    const actions = el('div', undefined, 'training-row');
    actions.append(button(source.reviewed_by ? 'Review / edit group' : 'Review source', () => reviewSource(source)));
    if (!project.examples.some(e => e.evidence.some(p => p.paper_id === source.paper_id))) actions.append(button('Remove', async () => {
      await change('remove_source', {paper_id: source.paper_id}); notice('Removed from this draft. Library papers and frozen versions are unchanged.');
    }));
    heading.append(el('strong', source.title), actions);
    row.append(heading, el('small', source.reviewed_by ? `Verified · ${source.group}` : 'Not verified')); list.append(row);
  } panel.append(list);
}
async function reviewSource(source) {
  const full = await api('?project=' + selected + '&source=' + encodeURIComponent(source.paper_id));
  openDialog('Review source', (content, error) => {
    content.append(el('h3', full.title), el('p', [full.author, full.year, full.doi].filter(Boolean).join(' · ')));
    const pdf = el('a', 'Open original PDF'); pdf.href = '/reader?paper_id=' + encodeURIComponent(source.paper_id); pdf.target = '_blank'; pdf.rel = 'noopener'; content.append(pdf);
    const pages = choose(full.pages.map(p => [String(p.page), `PDF page ${p.page}`]));
    const passage = el('pre', full.pages[0].text); pages.onchange = () => { passage.textContent = full.pages.find(p => p.page === Number(pages.value)).text; };
    const group = input('text', full.group); group.placeholder = 'e.g. cohort-name-site-recruitment-years'; group.maxLength = 160;
    const confirm = check('I checked the PDF identity and shared study/cohort membership.');
    const save = button('Save source review', async () => {
      try { await change('review_source', {paper_id: full.paper_id, group: group.value, confirmed: confirm.box.checked}); $('trainingDialog').close(); }
      catch (e) { error.textContent = e.message; }
    });
    content.append(field('Page', pages), passage, field('Study / cohort group', group),
      el('p', 'Use the same group for reused cohorts, preprints and their final publications. Use a distinct group for an unrelated study.', 'muted'), confirm.wrapper, save);
  });
}
function download(data, name) {
  const url = URL.createObjectURL(new Blob([typeof data === 'string' ? data : JSON.stringify(data, null, 2)], {type: 'application/json'}));
  const link = el('a'); link.href = url; link.download = name; link.click(); setTimeout(() => URL.revokeObjectURL(url), 1000);
}
function upload(label, callback) {
  const file = input('file'); file.accept = '.json,.jsonl'; file.hidden = true;
  const b = button(label, () => file.click());
  file.onchange = async () => {
    if (!file.files[0]) return; b.disabled = true;
    try {
      if (file.files[0].size > 850000) throw new Error('Import files must be smaller than 850 KB. Split large datasets into batches.');
      const raw = await file.files[0].text(); let data;
      try { data = JSON.parse(raw); } catch { data = raw.trim().split('\n').map(line => JSON.parse(line)); }
      await callback(Array.isArray(data) ? data : [data]);
    } catch (e) { notice(e.message, true); } finally { b.disabled = false; file.value = ''; }
  }; const wrapper = el('span'); wrapper.append(b, file); return wrapper;
}
function renderExamples(panel) {
  const actions = el('div', undefined, 'training-row');
  const add = button('New example', () => editExample()); add.disabled = !project.sources.length;
  actions.append(add, upload('Import JSON / JSONL', rows => change('import_examples', {examples: rows})),
    button('Example format', () => download([{question: 'Your question', answer: 'A checked answer with source citations',
      evidence: [{paper_id: project.sources[0]?.paper_id || 'PAPER_ID', page: 1, quote: 'An exact passage from this PDF page'}], label: null}], 'example-format.json')));
  panel.append(actions, el('p', 'Every answer needs human review. An exact source match checks the quotation, not whether the answer is scientifically correct.', 'muted'));
  const list = el('ul', undefined, 'training-list');
  for (const example of project.examples) {
    const row = el('li'), head = el('div', undefined, 'training-row');
    head.append(el('strong', example.question), button(example.reviewed_by ? 'Reviewed · edit' : 'Review / edit', () => editExample(example)));
    row.append(head, el('small', `${example.evidence.length} source passages`)); list.append(row);
  } panel.append(list);
}
async function editExample(example) {
  let evidence = example ? structuredClone(example.evidence) : [];
  const sourceList = project.sources.map(s => [s.paper_id, s.title]);
  const first = await api('?project=' + selected + '&source=' + encodeURIComponent(example?.evidence[0]?.paper_id || sourceList[0][0]));
  openDialog(example ? 'Review example' : 'New example', (content, error) => {
    const question = area(example?.question || ''), answer = area(example?.answer || '');
    question.maxLength = 4000; answer.maxLength = 16000;
    const form = el('div'); content.append(field('Question', question), field('Checked answer (include source IDs and pages)', answer), form);
    const source = choose(sourceList, first.paper_id), pages = choose(first.pages.map(p => [String(p.page), `PDF page ${p.page}`]));
    const passage = el('pre', first.pages[0].text), quote = area(); quote.placeholder = 'Copy a supporting passage from this page…'; quote.maxLength = 12000;
    let current = first, version = 0;
    pages.onchange = () => { passage.textContent = current.pages.find(p => p.page === Number(pages.value)).text; quote.value = ''; };
    source.onchange = async () => {
      const seq = ++version; quote.value = '';
      try {
        const data = await api('?project=' + selected + '&source=' + encodeURIComponent(source.value));
        if (seq !== version) return; current = data;
        pages.replaceChildren(...data.pages.map(p => { const o = el('option', `PDF page ${p.page}`); o.value = p.page; return o; }));
        passage.textContent = data.pages[0].text;
      } catch (e) { error.textContent = e.message; }
    };
    const evidenceList = el('ul', undefined, 'training-list');
    const drawEvidence = () => {
      evidenceList.replaceChildren(); evidence.forEach((v, i) => {
        const li = el('li'); li.append(el('small', `${v.paper_id} · PDF p. ${v.page}`), el('p', v.quote), button('Remove passage', () => { evidence.splice(i, 1); drawEvidence(); })); evidenceList.append(li);
      });
    }; drawEvidence();
    const attach = button('Add passage', () => {
      if (current.paper_id !== source.value) throw new Error('Wait for this source to load.');
      if (!quote.value.trim()) throw new Error('Copy a supporting passage first.');
      evidence.push({paper_id: source.value, page: Number(pages.value), quote: quote.value}); quote.value = ''; drawEvidence();
    });
    const details = el('details'); details.append(el('summary', 'Source passages'), field('Source', source), field('Page', pages), passage, field('Supporting quotation', quote), attach); details.open = !example;
    form.append(evidenceList, details);
    const label = choose([['', 'Not a classification example'], ['0', 'Negative · 0'], ['1', 'Positive · 1']], example?.label == null ? '' : String(example.label));
    const advanced = el('details'); advanced.append(el('summary', 'Optional classification label'), field('Reference label', label)); content.append(advanced);
    const reviewed = check('I verified the answer, citations and limitations against these sources.'); content.append(reviewed.wrapper);
    const actions = el('div', undefined, 'training-row');
    actions.append(button('Save example', async () => {
      try {
        const previousIds = new Set(project.examples.map(e => e.id));
        await change('save_example', {example: {id: example?.id, question: question.value, answer: answer.value,
          evidence, label: label.value === '' ? null : Number(label.value)}});
        const saved = example ? project.examples.find(e => e.id === example.id) : project.examples.find(e => !previousIds.has(e.id));
        if (reviewed.box.checked) await change('review_example', {example_id: saved.id, confirmed: true});
        $('trainingDialog').close();
      } catch (e) { error.textContent = e.message; }
    }, 'primary'));
    if (example) actions.append(button('Remove example', async () => {
      if (!confirm('Remove this draft example? Frozen dataset versions remain unchanged.')) return;
      await change('remove_example', {example_id: example.id}); $('trainingDialog').close();
    })); content.append(actions);
  });
}
function dataTable(headers, rows) {
  const table = el('table'), head = el('tr');
  for (const title of headers) { const cell = el('th', title); cell.scope = 'col'; head.append(cell); }
  const thead = el('thead'); thead.append(head); table.append(thead);
  const body = el('tbody');
  for (const values of rows) { const row = el('tr'); for (const v of values) row.append(el('td', String(v))); body.append(row); }
  table.append(body); const scroll = el('div', undefined, 'training-scroll'); scroll.append(table); return scroll;
}
function renderPreparation(panel) {
  panel.append(el('p', 'Check the dataset before using a GPU. Nothing here starts training.', 'muted'));
  const counts = el('div', undefined, 'training-summary');
  counts.append(el('span', `${project.sources.filter(s => s.reviewed_by).length}/${project.sources.length} sources reviewed`),
    el('span', `${project.examples.filter(e => e.reviewed_by).length}/${project.examples.length} examples reviewed`)); panel.append(counts);
  const seed = input('number', project.settings.seed), validation = input('number', project.settings.validation), test = input('number', project.settings.test), folds = input('number', project.settings.folds);
  for (const i of [validation, test]) { i.min = 5; i.max = 30; i.step = 1; } seed.min = 0; seed.max = 2147483647; folds.min = 2; folds.max = 10;
  const settings = el('details'); settings.append(el('summary', 'Split settings'),
    el('p', 'Percentages apply to independent study/cohort groups, not individual passages. Earlier frozen assignments stay protected.', 'muted'),
    field('Random seed', seed), field('Validation groups (%)', validation), field('Held-out test groups (%)', test), field('Cross-validation folds (planning only)', folds));
  panel.append(settings);
  const checkButton = button('Check dataset', async () => {
    const projectId = selected;
    notice('Checking sources, reviews and split boundaries…');
    await change('save_settings', {settings: {...project.settings, seed: Number(seed.value), validation: Number(validation.value), test: Number(test.value), folds: Number(folds.value)}});
    if (selected !== projectId) return;
    const revision = project.revision;
    const report = await api('', {action: 'prepare', project_id: projectId, revision});
    if (selected !== projectId || project.revision !== revision) return;
    preparation = report; render();
    notice(report.ready_to_freeze ? 'Dataset checks passed. No training was started.' : 'A few items need attention before freezing.');
  }, 'primary');
  panel.append(checkButton);
  const reportBox = el('section', undefined, 'training-checks'); reportBox.setAttribute('aria-live', 'polite'); panel.append(reportBox);
  if (preparation?.revision === project.revision) {
    reportBox.append(el('h3', preparation.ready_to_freeze ? 'Ready to freeze' : 'Next steps'));
    for (const item of preparation.blockers) {
      const row = el('div', undefined, 'training-row'); row.append(el('p', item.message), button('Open ' + item.tab, () => switchTab(item.tab))); reportBox.append(row);
    }
    if (preparation.split) {
      const split = preparation.split;
      reportBox.append(dataTable(['Partition', 'Examples', 'Study groups'], ['train', 'validation', 'test'].map(s => [s, split.counts[s], split.group_counts[s] || 0])));
      const details = el('details'); details.append(el('summary', 'Inspect planned source assignments'), dataTable(['Paper', 'Study / cohort', 'Partition'], split.sources.map(s => [s.title, s.group, s.split]))); reportBox.append(details);
    }
    for (const warning of preparation.warnings) reportBox.append(el('p', warning, 'training-caption'));
    reportBox.append(el('small', 'This checks data and grouping, not scientific accuracy, tokenizer limits or GPU memory.'));
  }
  const checked = check('I reviewed shared cohorts, duplicates and permitted use of these training data.'); panel.append(checked.wrapper);
  const freeze = button('Freeze dataset', async () => {
    await change('freeze', {confirmed: checked.box.checked});
    notice('Dataset frozen. Later edits will not change this version.'); switchTab('training');
  });
  const updateFreeze = () => { freeze.disabled = !preparation?.ready_to_freeze || preparation.revision !== project.revision || !checked.box.checked; };
  checked.box.onchange = updateFreeze; updateFreeze(); panel.append(freeze);
  for (const control of [seed, validation, test, folds]) control.oninput = () => {
    preparation = null; reportBox.replaceChildren(el('p', 'Settings changed. Check the dataset again.', 'muted')); updateFreeze();
  };
}
function renderTraining(panel) {
  if (!project.snapshots.length) panel.append(button('Prepare dataset', () => switchTab('prepare')));
  const versions = choose(project.snapshots.map((s, i) => [s.id, `Version ${i + 1} · ${s.manifest.counts.train} train / ${s.manifest.counts.validation} validation / ${s.manifest.counts.test} test`]));
  if (project.snapshots.length) versions.value = project.snapshots.at(-1).id;
  panel.append(field('Dataset version', versions));
  const splitInfo = el('div'); panel.append(splitInfo);
  const drawSplit = () => {
    splitInfo.replaceChildren(); const s = project.snapshots.find(s => s.id === versions.value); if (!s) return;
    for (const warning of s.manifest.warnings) splitInfo.append(el('small', warning));
    const detail = el('details'); detail.append(el('summary', 'Inspect source assignments'));
    const table = el('table'), head = el('tr'); for (const value of ['Paper', 'Group', 'Split']) head.append(el('th', value)); table.append(head);
    for (const [id, value] of Object.entries(s.manifest.groups)) { const tr = el('tr'); tr.append(el('td', s.manifest.sources[id].title), el('td', s.manifest.sources[id].group), el('td', value.split)); table.append(tr); }
    const scroll = el('div', undefined, 'training-scroll'); scroll.append(table); detail.append(scroll); splitInfo.append(detail);
  }; drawSplit();
  const exportButton = button('Export frozen dataset', async () => download(await api('?project=' + selected + '&export=' + versions.value), 'training-dataset.json')); exportButton.disabled = !project.snapshots.length; panel.append(exportButton);
  const cv = el('details'), cvResult = el('div'); cv.append(el('summary', 'Cross-validation plan'));
  const cvButton = button('Preview grouped folds', async () => {
    const plan = await api('', {action: 'plan_cv', project_id: selected, snapshot_id: versions.value, folds: project.settings.folds, seed: project.settings.seed});
    if (!panel.isConnected) return;
    cvResult.replaceChildren(el('p', `${plan.folds.length} folds · ${plan.final_test_ids.length} final-test examples kept separate · no training started.`, 'muted'),
      dataTable(['Fold', 'Training', 'Early stopping', 'Assessment'], plan.folds.map(f => [f.fold, f.counts.train, f.counts.validation, f.counts.assessment])),
      button('Download fold plan', () => download(plan, 'grouped-cv-plan.json')));
    for (const warning of plan.warnings) cvResult.append(el('small', warning));
  }); cvButton.disabled = !project.snapshots.length;
  cv.append(el('p', 'Uses the saved fold count and seed. Planning does not run cross-validation or measure model quality.', 'muted'), cvButton, cvResult); panel.append(cv);
  const models = state.runtime.models;
  const model = choose([['', 'Choose a training checkpoint'], ...models.map(m => [m.name, m.name + (m.present ? '' : ' · missing checkpoint')])], project.settings.model);
  if (project.settings.model && !models.some(m => m.name === project.settings.model)) { const option = el('option', project.settings.model + ' · not configured on this host'); option.value = project.settings.model; model.append(option); model.value = project.settings.model; }
  for (const option of model.options) if (option.value && !models.some(m => m.name === option.value && m.present)) option.disabled = true;
  panel.append(el('h3', 'Training host'), el('p', state.runtime.enabled ? 'Training is enabled on this host.' : 'Dataset preparation is available. A host administrator must configure the optional GPU worker before training.', 'muted'), field('Training checkpoint', model));
  const backend = el('p', state.runtime.backend?.message || 'Backend has not been checked.', 'muted'); panel.append(backend);
  const probe = button('Check training host', async () => { const info = await api('', {action: 'probe'}); state.runtime = info; backend.textContent = info.backend.message; }); probe.disabled = !state.can_train; panel.append(probe);
  const opts = project.settings.options;
  const steps = input('number', opts.steps), context = input('number', opts.context), rank = input('number', opts.rank), rate = input('number', opts.learning_rate), accumulation = input('number', opts.accumulation);
  for (const [control, min, max] of [[steps, 1, 2000], [context, 512, 8192], [rank, 4, 64], [accumulation, 1, 32]]) { control.min = min; control.max = max; control.step = 1; }
  rate.min = 0.000001; rate.max = 0.001; rate.step = 'any';
  const currentSettings = () => ({...project.settings, model: model.value, options: {steps: Number(steps.value), context: Number(context.value), rank: Number(rank.value), learning_rate: Number(rate.value), accumulation: Number(accumulation.value)}});
  const advanced = el('details'); advanced.append(el('summary', 'Pilot settings'), field('Maximum optimiser steps', steps), field('Context limit (no silent truncation)', context),
    field('LoRA rank', rank), field('Learning rate', rate), field('Gradient accumulation', accumulation)); panel.append(advanced);
  panel.append(button('Save training settings', async () => { await change('save_settings', {settings: currentSettings()}); notice('Settings saved. No training was started.'); }));
  panel.append(el('p', 'One GPU job at a time. The worker refuses a busy GPU; it never unloads another model. This is not a reservation against jobs started outside OriginRAG.', 'muted'));
  const start = button('Start pilot training', async () => {
    if (!confirm('Start a separate GPU training job on this host? Your chat model will not change.')) return;
    await change('start', {confirmed: true, snapshot_id: versions.value, model: model.value, options: currentSettings().options});
    notice('Worker started. Progress appears below.');
  }, 'primary');
  const updateStart = () => { start.disabled = !state.can_train || !state.runtime.enabled || !models.some(m => m.name === model.value && m.present) || !project.snapshots.some(s => s.id === versions.value && s.manifest.training_permitted !== false); };
  model.onchange = updateStart; versions.onchange = () => { drawSplit(); cvResult.replaceChildren(); updateStart(); }; updateStart(); panel.append(start);
  panel.append(el('p', 'Loss measures prediction of reviewed answers, not scientific correctness. Evaluate responses before considering deployment.', 'muted'));
  const runs = el('div'); runs.id = 'trainingRuns'; panel.append(runs); renderRuns();
}
function chart(points) {
  const ns = 'http://www.w3.org/2000/svg', svg = document.createElementNS(ns, 'svg'); svg.classList.add('training-chart'); svg.setAttribute('viewBox', '0 0 640 150'); svg.setAttribute('role', 'img');
  svg.setAttribute('aria-label', 'Training loss in turquoise and validation loss in amber. Exact values are available below.');
  const values = points.flatMap(p => [p.train_loss, p.validation_loss]).filter(Number.isFinite);
  if (!values.length) return svg;
  const min = Math.min(...values), max = Math.max(...values), last = Math.max(1, ...points.map(p => p.step));
  for (const [metric, color] of [['train_loss', '#40cabb'], ['validation_loss', '#deb968']]) {
    const line = document.createElementNS(ns, 'polyline'); line.setAttribute('fill', 'none'); line.setAttribute('stroke', color); line.setAttribute('stroke-width', '2');
    line.setAttribute('points', points.filter(p => Number.isFinite(p[metric])).map(p => `${30 + 590 * p.step / last},${130 - 110 * (p[metric] - min) / Math.max(.01, max - min)}`).join(' ')); svg.append(line);
  } return svg;
}
function renderRuns() {
  const list = $('trainingRuns'); if (!list) return; list.replaceChildren(el('h3', 'Runs'));
  for (const run of [...project.runs].reverse()) {
    const row = el('article', undefined, 'training-run'), p = run.progress;
    row.append(el('strong', `${run.mode === 'train' ? 'Training' : 'Held-out comparison'} · ${run.model}`), el('small', new Date(run.created * 1000).toLocaleString()), el('p', `${p.state} · ${p.phase || p.message || ''}`));
    if (p.message && p.phase) row.append(el('p', p.message, 'training-error'));
    if (p.heartbeat_stale) row.append(el('p', 'Worker heartbeat is delayed. Progress may be interrupted; no completion has been confirmed.', 'training-error'));
    if (p.total_steps > 0) {
      const progress = el('progress'); progress.max = p.total_steps; progress.value = p.step || 0; progress.setAttribute('aria-label', 'Completed steps');
      row.append(progress, el('small', `${p.step || 0} / ${p.total_steps} steps${p.stopped_early ? ' · early stopping' : ''}`));
    }
    if (p.metrics?.length) {
      row.append(chart(p.metrics), el('p', 'Turquoise: training loss · Amber: validation loss', 'training-caption'));
      const details = el('details'); details.append(el('summary', 'Metric values'));
      const table = el('table'), head = el('tr'); for (const t of ['Step', 'Train loss', 'Validation loss', 'Training tok/s', 'Peak GPU GiB']) head.append(el('th', t)); table.append(head);
      for (const point of p.metrics) { const tr = el('tr'); for (const name of ['step', 'train_loss', 'validation_loss', 'training_tokens_per_second', 'gpu_peak_gib']) tr.append(el('td', Number.isFinite(point[name]) ? name === 'step' ? String(point[name]) : point[name].toFixed(3) : '—')); table.append(tr); }
      const scroll = el('div', undefined, 'training-scroll'); scroll.append(table); details.append(scroll); row.append(details);
    }
    if (['queued', 'loading', 'running', 'evaluating'].includes(p.state)) {
      const stop = button('Stop job', async () => { await api('', {action: 'cancel', project_id: selected, run_id: run.id}); notice('Stop requested. The worker will stop at the next safe boundary.'); }); stop.disabled = !state.can_train; row.append(stop);
    }
    if (run.mode === 'train' && p.state === 'completed') {
      const compare = button('Compare held-out answers', async () => {
        if (!confirm('Open the held-out test and generate baseline and adapter answers for up to 50 questions? After inspecting these, do not treat them as an untouched final test.')) return;
        await change('evaluate', {confirmed: true, run_id: run.id, snapshot_id: run.snapshot_id, model: run.model});
      }); compare.disabled = !state.can_train || !state.runtime.enabled; row.append(compare);
    } list.append(row);
  }
}
function renderEvaluation(panel) {
  panel.append(el('p', 'Compare baseline and adapter answers on identical held-out sources. Check factual accuracy, citations, missing information and study/cohort confusion. Lower loss alone is not a quality verdict.', 'muted'));
  const choices = project.runs.filter(r => r.mode === 'evaluate' && r.progress.state === 'completed');
  if (!choices.length) panel.append(el('p', 'No completed held-out comparison yet. Start one from a completed training run.'));
  for (const run of choices) panel.append(button('Open comparison · ' + new Date(run.created * 1000).toLocaleString(), async () => {
    let result = await api('?project=' + selected + '&results=' + run.id);
    const existing = $('trainingComparison'); existing?.remove();
    const view = el('section'); view.id = 'trainingComparison';
    const summary = el('p', undefined, 'muted');
    const updateSummary = () => { summary.textContent = ['baseline', 'candidate'].map(name => {
      const counts = result.review_summary[name], n = Object.values(counts).reduce((a, b) => a + b, 0);
      return `${name === 'baseline' ? 'Original' : 'Adapter'}: ${counts.correct} correct / ${n} human-reviewed`;
    }).join(' · '); }; updateSummary();
    view.append(el('h3', `${result.evaluated} of ${result.test_total} held-out examples`), summary, button('Download comparison and reviews', () => download(result, 'heldout-comparison.json')));
    for (const row of result.rows) {
      const details = el('details'); details.append(el('summary', row.question.split('Question:\n').at(-1)));
      const columns = el('div', undefined, 'training-results');
      for (const name of ['baseline', 'candidate']) {
        const col = el('div'), reviewed = result.reviews[row.id]?.[name];
        col.append(el('h3', name === 'baseline' ? 'Original model' : 'Fine-tuned adapter'), el('pre', row[name]), el('small', `${row[name + '_tokens']} generated tokens · ${row[name + '_seconds']} seconds`));
        const rating = choose([['', 'Not reviewed'], ['correct', 'Correct and supported'], ['partly_correct', 'Partly correct / incomplete'], ['incorrect', 'Incorrect / unsupported']], reviewed?.rating || '');
        const note = area(reviewed?.note || ''); note.maxLength = 2000;
        col.append(field('Human assessment', rating), field('Review notes', note), button('Save answer review', async () => {
          result = await api('', {action: 'review_output', project_id: selected, run_id: run.id, example_id: row.id,
            variant: name, rating: rating.value, note: note.value, reviews_revision: result.reviews_revision});
          updateSummary(); notice('Answer review saved.');
        })); columns.append(col);
      }
      const evidence = el('details'); evidence.append(el('summary', 'Reference answer and supplied sources'), el('pre', row.reference), el('pre', row.question)); details.append(columns, evidence); view.append(details);
    } panel.append(view);
  }));
  const classification = el('details'); classification.append(el('summary', 'Optional classification metrics (ROC-AUC)'));
  classification.append(el('p', 'Only for binary-labelled test tasks. Upload external probabilities for every test example; these are not automatically measured chat-quality scores. Both classes are required for ROC-AUC.', 'muted'));
  const run = choose(project.runs.filter(r => r.mode === 'train').map(r => [r.id, `${r.model} · ${new Date(r.created * 1000).toLocaleString()}`]));
  const report = el('pre');
  classification.append(field('Dataset from run', run), el('p', 'JSON rows: {"id":"frozen example ID","baseline_score":0.2,"candidate_score":0.7}'), upload('Import probabilities', async rows => {
    const result = await api('', {action: 'classification', project_id: selected, run_id: run.value, rows}); report.textContent = JSON.stringify(result, null, 2);
  }), report); panel.append(classification);
}
load().catch(e => notice(e.message, true));
window.addEventListener('pagehide', () => clearTimeout(polling));
