import json
from pathlib import Path

import pytest

from test_web_models import models_server as models_server
from test_web_chat import http_request, web_chat


def request(port, path='/api/training', headers=None, payload=None):
    status, _, body, _ = http_request(port, 'POST' if payload is not None else 'GET', path, headers=headers, payload=payload)
    return status, json.loads(body)


def test_training_auth_csrf_and_private_workspace(models_server, monkeypatch):
    port, accounts, _ = models_server
    monkeypatch.delenv('ORIGINRAG_TRAINING_ENABLED', raising=False)
    monkeypatch.delenv('ORIGINRAG_TRAINING_MODELS', raising=False)
    monkeypatch.delenv('ORIGINRAG_TRAINING_USERS', raising=False)
    if accounts:
        assert request(port)[0] == 401
        headers = accounts['admin']
        assert request(port, headers=headers)[1]['can_train']
        assert not request(port, headers=accounts['reader'])[1]['can_train']
        assert request(port, headers=accounts['reader'], payload={'action': 'probe'})[0] == 403
        assert request(port, headers={'Cookie': headers['Cookie']}, payload={'action': 'create', 'name': 'test'})[0] == 403
    else:
        data = request(port)[1]
        headers = {'X-OriginRAG-Local-Token': data['local_token']}
        assert request(port, payload={'action': 'create', 'name': 'test'})[0] == 403
        for extras in [{'Origin': 'https://evil.example'}, {'Host': 'evil.example'}, {'Sec-Fetch-Site': 'cross-site'}]:
            assert request(port, headers={**headers, **extras}, payload={'action': 'create', 'name': 'test'})[0] == 403
    status, created = request(port, headers=headers, payload={'action': 'create', 'name': 'Private study'})
    assert status == 200
    project_id = created['project_id']
    result = request(port, '/api/training?project=' + project_id, headers=headers)[1]
    assert result['project']['name'] == 'Private study'
    assert request(port, headers=headers, payload={'action': 'start', 'confirmed': True})[0] == 400
    if accounts:
        assert request(port, '/api/training?project=' + project_id, headers=accounts['reader'])[0] == 400
        assert request(port, headers=accounts['reader'])[1]['projects'] == []
    assert request(port, headers=headers, payload={'action': 'freeze', 'project_id': project_id,
                                                  'revision': -1, 'confirmed': True})[0] == 409


def test_training_page_and_model_link_are_served(models_server):
    port, accounts, _ = models_server
    headers = accounts.get('admin', {})
    status, _, body, _ = http_request(port, 'GET', '/training', headers=headers)
    assert status == 200
    assert b'training.mjs' in body and b'Fine-tuning' in body
    assert 'Fine-tuning workspace' in web_chat.INDEX_HTML
    assert request(port, '/api/training?catalogue=', headers=headers)[1]['items'] == []


def test_cv_plan_api_is_private_and_never_starts_a_job(models_server):
    from originrag.training_store import TrainingStore
    from originrag.training_data import freeze_dataset
    from test_training_data import dataset
    port, accounts, _ = models_server
    headers = accounts.get('admin', {})
    if not accounts:
        headers = {'X-OriginRAG-Local-Token': request(port)[1]['local_token']}
    status, created = request(port, headers=headers, payload={'action': 'create', 'name': 'CV planning'})
    assert status == 200
    project_id = created['project_id']
    databases = list((web_chat.REPO_ROOT / 'sessions').rglob('workspace.sqlite3'))
    assert len(databases) == 1
    store = TrainingStore(databases[0].parent.parent)
    project, sources = dataset(12)
    snapshot = freeze_dataset(project, sources)
    snapshot_id = 'a' * 32
    with store.connect() as db:
        db.execute('INSERT INTO snapshots VALUES (?,?,?)', (snapshot_id, project_id, json.dumps(snapshot)))
    payload = {'action': 'plan_cv', 'project_id': project_id, 'snapshot_id': snapshot_id, 'folds': 5}
    status, plan = request(port, headers=headers, payload=payload)
    assert status == 200 and len(plan['folds']) == 5
    assert plan['final_test_evaluated'] is False
    assert not store.get(project_id)['runs']
    assert request(port, headers=headers, payload={**payload, 'folds': 99})[0] == 400
    if accounts:
        assert request(port, headers=accounts['reader'], payload=payload)[0] == 400
    else:
        assert request(port, payload=payload)[0] == 403


def test_training_browser_create_and_empty_backend(models_server, monkeypatch):
    playwright = pytest.importorskip('playwright.sync_api')
    port, accounts, _ = models_server
    monkeypatch.delenv('ORIGINRAG_TRAINING_ENABLED', raising=False)
    monkeypatch.delenv('ORIGINRAG_TRAINING_MODELS', raising=False)
    base = f'http://127.0.0.1:{port}'
    with playwright.sync_playwright() as p:
        browser = p.chromium.launch()
        context = browser.new_context(viewport={'width': 1280, 'height': 900})
        if accounts:
            context.add_cookies([{'name': c.split('=', 1)[0], 'value': c.split('=', 1)[1], 'url': base}
                                for c in accounts['admin']['Cookie'].split('; ')])
        page = context.new_page()
        errors = []
        page.on('pageerror', lambda e: errors.append(str(e)))
        page.goto(base + '/library')
        training_link = page.locator('#globalNavigation').get_by_role('link', name='Training', exact=True)
        training_link.click()
        page.wait_for_url(base + '/training')
        playwright.expect(training_link).to_have_attribute('aria-current', 'page')
        page.locator('#newTraining').click()
        page.get_by_label('Name', exact=True).fill('Var pilot')
        page.get_by_role('button', name='Create', exact=True).click()
        playwright.expect(page.locator('#trainingMain h2')).to_have_text('Var pilot')
        page.get_by_role('tab', name='Examples', exact=True).click()
        playwright.expect(page.get_by_role('button', name='New example')).to_be_disabled()
        page.get_by_role('tab', name='Training', exact=True).click()
        playwright.expect(page.get_by_role('button', name='Start pilot training')).to_be_disabled()
        page.get_by_role('button', name='Prepare dataset', exact=True).click()
        playwright.expect(page.get_by_role('button', name='Freeze dataset', exact=True)).to_be_disabled()
        page.get_by_role('button', name='Check dataset', exact=True).click()
        playwright.expect(page.locator('.training-checks')).to_contain_text('Choose papers')
        playwright.expect(page.locator('.training-checks')).to_contain_text('Add source-grounded questions')
        page.reload()
        playwright.expect(page.locator('#trainingMain h2')).to_have_text('Var pilot')
        page.get_by_role('tab', name='Evaluation', exact=True).click()
        playwright.expect(page.locator('#trainingPanel')).to_contain_text('No completed held-out comparison')
        page.set_viewport_size({'width': 390, 'height': 844})
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth + 1')
        training_link.click()
        playwright.expect(page.get_by_role('heading', name='Fine-tuning', exact=True)).to_be_visible()
        first_link = page.locator('#globalNavigation nav a').first
        first_link.click()
        page.wait_for_url(base + '/chat')
        assert not errors
        browser.close()


def test_browser_loss_curve_and_persistent_answer_reviews(models_server, monkeypatch):
    import time
    from originrag.training_store import TrainingStore
    from originrag.training_runtime import atomic_json
    playwright = pytest.importorskip('playwright.sync_api')
    port, accounts, _ = models_server
    headers = accounts.get('admin', {})
    if not accounts:
        headers = {'X-OriginRAG-Local-Token': request(port)[1]['local_token']}
    status, created = request(port, headers=headers, payload={'action': 'create', 'name': 'Evaluation fixture'})
    assert status == 200
    project_id = created['project_id']
    candidates = list((web_chat.REPO_ROOT / 'sessions').rglob('workspace.sqlite3'))
    assert len(candidates) == 1
    store = TrainingStore(candidates[0].parent.parent)
    for run_id, mode in [('a' * 32, 'train'), ('b' * 32, 'evaluate')]:
        store.add_run(project_id, {'id': run_id, 'mode': mode, 'model': 'fake-test-model', 'created': time.time()})
        folder = store.directory / 'runs' / run_id
        atomic_json(folder / 'status.json', {'state': 'completed', 'step': 2, 'total_steps': 2,
            'metrics': [{'step': 0, 'validation_loss': 2.0}, {'step': 2, 'train_loss': 1.1, 'validation_loss': 1.4}] if mode == 'train' else []})
    atomic_json(folder / 'evaluation.json', {'evaluated': 1, 'test_total': 1, 'rows': [{
        'id': 'heldout1', 'question': 'Sources:\nSource excerpt\n\nQuestion:\nWhat was observed?',
        'reference': 'Reference answer.', 'baseline': 'Original response.', 'candidate': 'Adapter response.',
        'baseline_tokens': 10, 'candidate_tokens': 12, 'baseline_seconds': 1.2, 'candidate_seconds': 1.3}]})
    monkeypatch.delenv('ORIGINRAG_TRAINING_ENABLED', raising=False)
    base = f'http://127.0.0.1:{port}'
    with playwright.sync_playwright() as p:
        browser = p.chromium.launch()
        context = browser.new_context()
        if accounts:
            context.add_cookies([{'name': c.split('=', 1)[0], 'value': c.split('=', 1)[1], 'url': base}
                                for c in accounts['admin']['Cookie'].split('; ')])
        page = context.new_page(); errors = []
        page.on('pageerror', lambda e: errors.append(str(e)))
        page.goto(base + '/training?project=' + project_id)
        page.get_by_role('tab', name='Training', exact=True).click()
        playwright.expect(page.locator('.training-chart polyline')).to_have_count(2)
        page.get_by_text('Metric values', exact=True).click()
        playwright.expect(page.locator('#trainingRuns table')).to_contain_text('1.400')
        page.get_by_role('tab', name='Evaluation', exact=True).click()
        page.get_by_role('button', name='Open comparison').click()
        page.get_by_text('What was observed?', exact=True).click()
        candidate = page.locator('.training-results > div').filter(has_text='Fine-tuned adapter')
        candidate.get_by_label('Human assessment', exact=True).select_option('partly_correct')
        candidate.get_by_label('Review notes', exact=True).fill('Missing a limitation.')
        candidate.get_by_role('button', name='Save answer review').click()
        playwright.expect(page.locator('#trainingNotice')).to_have_text('Answer review saved.')
        page.reload()
        page.get_by_role('tab', name='Evaluation', exact=True).click()
        page.get_by_role('button', name='Open comparison').click()
        page.get_by_text('What was observed?', exact=True).click()
        playwright.expect(candidate.get_by_label('Review notes')).to_have_value('Missing a limitation.')
        assert not errors
        browser.close()


def test_browser_source_review_examples_and_frozen_export(models_server, monkeypatch):
    import os
    from test_training_data import dataset
    playwright = pytest.importorskip('playwright.sync_api')
    port, accounts, _ = models_server
    _, sources = dataset(3)
    extraction = web_chat.REPO_ROOT / 'data' / 'extracted_text'
    extraction.mkdir(parents=True)
    for source in sources.values():
        (extraction / (source['paper_id'] + '.json')).write_text(json.dumps(source))
    monkeypatch.setattr(web_chat, 'library_catalog', lambda: tuple(sources.values()))
    monkeypatch.delenv('ORIGINRAG_TRAINING_ENABLED', raising=False)
    monkeypatch.delenv('ORIGINRAG_TRAINING_MODELS', raising=False)
    base = f'http://127.0.0.1:{port}'
    with playwright.sync_playwright() as p:
        browser = p.chromium.launch()
        context = browser.new_context(viewport={'width': 1440, 'height': 1000})
        if accounts:
            context.add_cookies([{'name': c.split('=', 1)[0], 'value': c.split('=', 1)[1], 'url': base}
                                for c in accounts['admin']['Cookie'].split('; ')])
        page = context.new_page(); errors = []
        page.on('pageerror', lambda e: errors.append(str(e)))
        page.goto(base + '/training')
        page.get_by_role('button', name='New', exact=True).click()
        page.get_by_label('Name', exact=True).fill('Source-grounded pilot')
        page.get_by_role('button', name='Create', exact=True).click()
        page.get_by_text('Choose papers', exact=True).click()
        for source in sources.values():
            page.get_by_label(source['title'], exact=True).check()
        page.get_by_role('button', name='Add selected papers', exact=True).click()
        playwright.expect(page.get_by_role('heading', name='3 project sources')).to_be_visible()
        for source in sources.values():
            item = page.locator('#trainingPanel li').filter(has_text=source['title'])
            item.get_by_role('button', name='Review source', exact=True).click()
            page.get_by_label('Study / cohort group', exact=True).fill(source['group'])
            page.get_by_label('I checked the PDF identity and shared study/cohort membership.', exact=True).check()
            page.get_by_role('button', name='Save source review', exact=True).click()
            playwright.expect(page.locator('#trainingDialog')).not_to_be_visible()
        page.get_by_role('tab', name='Examples', exact=True).click()
        for i, source in enumerate(sources.values()):
            page.get_by_role('button', name='New example', exact=True).click()
            page.get_by_label('Question', exact=True).fill(f'What did experiment {i} measure?')
            page.get_by_label('Checked answer (include source IDs and pages)', exact=True).fill(f'A protein [P{i}, PDF p. 1].')
            page.get_by_label('Source', exact=True).select_option(source['paper_id'])
            playwright.expect(page.locator('#trainingDialog pre')).to_contain_text(source['pages'][0]['text'])
            page.get_by_label('Supporting quotation', exact=True).fill(source['pages'][0]['text'])
            page.get_by_role('button', name='Add passage', exact=True).click()
            page.get_by_label('I verified the answer, citations and limitations against these sources.', exact=True).check()
            page.get_by_role('button', name='Save example', exact=True).click()
            playwright.expect(page.locator('#trainingDialog')).not_to_be_visible()
        page.get_by_role('tab', name='Prepare', exact=True).click()
        page.get_by_role('button', name='Check dataset', exact=True).click()
        playwright.expect(page.locator('.training-checks')).to_contain_text('Ready to freeze')
        page.get_by_label('I reviewed shared cohorts, duplicates and permitted use of these training data.', exact=True).check()
        page.get_by_role('button', name='Freeze dataset', exact=True).click()
        playwright.expect(page.locator('#trainingNotice')).to_contain_text('Dataset frozen')
        playwright.expect(page.get_by_label('Dataset version')).to_contain_text('1 train / 1 validation / 1 test')
        with page.expect_download() as saved:
            page.get_by_role('button', name='Export frozen dataset', exact=True).click()
        exported = json.loads(Path(saved.value.path()).read_text())
        assert set(exported['splits']) == {'train', 'validation', 'test'}
        assert exported['manifest']['counts'] == {'train': 1, 'validation': 1, 'test': 1}
        assert not errors
        if os.environ.get('ORIGINRAG_TRAINING_SCREENSHOT') and not accounts:
            page.screenshot(path=os.environ['ORIGINRAG_TRAINING_SCREENSHOT'], full_page=True)
        browser.close()
