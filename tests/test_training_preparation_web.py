import json
import os
from pathlib import Path

import pytest

from originrag.training_store import TrainingStore
from test_training_data import dataset
from test_web_models import models_server as models_server
from test_web_training import request, web_chat


def headers_for(port, accounts):
    return accounts.get('admin') or {'X-OriginRAG-Local-Token': request(port)[1]['local_token']}


@pytest.fixture
def prepared_server(models_server, monkeypatch):
    port, accounts, manager = models_server
    monkeypatch.setenv('ORIGINRAG_TRAINING_ENABLED', '0')
    checkpoint = web_chat.REPO_ROOT / 'fake-checkpoint'
    checkpoint.mkdir()
    (checkpoint / 'config.json').write_text('{}')
    (checkpoint / 'model.safetensors').write_bytes(b'test fixture, not model weights')
    monkeypatch.setenv('ORIGINRAG_TRAINING_MODELS', json.dumps({'local-qwen': str(checkpoint)}))
    from originrag.training_runtime import TrainingRuntime
    def forbidden(*args, **kwargs):
        raise AssertionError('Preparation must not start a GPU job')
    monkeypatch.setattr(TrainingRuntime, 'start', forbidden)
    headers = headers_for(port, accounts)
    status, created = request(port, headers=headers, payload={'action': 'create', 'name': 'Reviewed biology pilot'})
    assert status == 200
    project_id = created['project_id']
    path, = (web_chat.REPO_ROOT / 'sessions').rglob('workspace.sqlite3')
    store = TrainingStore(path.parent.parent)
    examples, sources = dataset(9)
    with store.connect() as db:
        project = store._project(db, project_id)
        project['examples'] = examples['examples']
        db.execute('UPDATE projects SET state=? WHERE id=?', (json.dumps(project), project_id))
        for paper_id, source in sources.items():
            db.execute('INSERT INTO sources VALUES (?,?,?)', (project_id, paper_id, json.dumps(source)))
    return port, accounts, headers, store, project_id


def test_preparation_api_is_private_revision_safe_and_never_runs_training(prepared_server):
    port, accounts, headers, store, project_id = prepared_server
    data = {'action': 'prepare', 'project_id': project_id, 'revision': 0}
    status, report = request(port, headers=headers, payload=data)
    assert status == 200 and report['ready_to_freeze'] and not report['training_started']
    assert not store.get(project_id)['snapshots'] and not store.get(project_id)['runs']
    assert request(port, headers=headers, payload={**data, 'revision': 999})[0] == 409
    if accounts:
        assert request(port, headers=accounts['reader'], payload=data)[0] == 400
    else:
        assert request(port, payload=data)[0] == 403
    assert request(port, headers=headers, payload={'action': 'save_settings', 'project_id': project_id,
        'revision': 0, 'settings': {'options': {'context': 0}}})[0] == 400
    assert store.get(project_id)['revision'] == 0


def browser_context(browser, base, accounts, width=1360):
    context = browser.new_context(viewport={'width': width, 'height': 950})
    if accounts:
        context.add_cookies([{'name': c.split('=', 1)[0], 'value': c.split('=', 1)[1], 'url': base}
                            for c in accounts['admin']['Cookie'].split('; ')])
    return context


def test_browser_custom_settings_checks_freeze_and_cv_without_training(prepared_server):
    playwright = pytest.importorskip('playwright.sync_api')
    port, accounts, headers, store, project_id = prepared_server
    base = f'http://127.0.0.1:{port}'
    with playwright.sync_playwright() as p:
        browser = p.chromium.launch()
        context = browser_context(browser, base, accounts)
        page = context.new_page(); errors = []
        page.on('pageerror', lambda e: errors.append(str(e)))
        page.goto(base + '/training?project=' + project_id + '&tab=prepare')
        page.get_by_text('Split settings', exact=True).click()
        page.get_by_label('Random seed', exact=True).fill('18')
        page.get_by_label('Validation groups (%)', exact=True).fill('20')
        page.get_by_label('Held-out test groups (%)', exact=True).fill('20')
        page.get_by_label('Cross-validation folds (planning only)', exact=True).fill('3')
        page.get_by_role('button', name='Check dataset', exact=True).click()
        playwright.expect(page.locator('.training-checks')).to_contain_text('Ready to freeze')
        playwright.expect(page.locator('.training-checks')).to_contain_text('not scientific accuracy')
        if os.environ.get('ORIGINRAG_TRAINING_SCREENSHOT') and not accounts:
            page.screenshot(path=os.environ['ORIGINRAG_TRAINING_SCREENSHOT'], full_page=True)
        assert store.get(project_id)['settings']['folds'] == 3
        page.get_by_role('tab', name='Training', exact=True).click()
        page.get_by_label('Training checkpoint', exact=True).select_option('local-qwen')
        page.get_by_text('Pilot settings', exact=True).click()
        for label, value in [('Maximum optimiser steps', '40'), ('Context limit (no silent truncation)', '3072'),
                             ('LoRA rank', '8'), ('Learning rate', '0.00005'), ('Gradient accumulation', '8')]:
            page.get_by_label(label, exact=True).fill(value)
        page.get_by_role('button', name='Save training settings', exact=True).click()
        playwright.expect(page.locator('#trainingNotice')).to_have_text('Settings saved. No training was started.')
        page.reload()
        playwright.expect(page.get_by_role('tab', name='Training', exact=True)).to_have_attribute('aria-selected', 'true')
        playwright.expect(page.get_by_label('LoRA rank', exact=True)).to_have_value('8')
        playwright.expect(page.get_by_label('Context limit (no silent truncation)', exact=True)).to_have_value('3072')
        playwright.expect(page.get_by_label('Training checkpoint', exact=True)).to_have_value('local-qwen')
        playwright.expect(page.get_by_role('button', name='Start pilot training')).to_be_disabled()
        page.get_by_role('tab', name='Prepare', exact=True).click()
        page.get_by_role('button', name='Check dataset', exact=True).click()
        playwright.expect(page.locator('.training-checks')).to_contain_text('Ready to freeze')
        page.get_by_label('I reviewed shared cohorts, duplicates and permitted use of these training data.').check()
        playwright.expect(page.get_by_role('button', name='Freeze dataset')).to_be_enabled()
        page.get_by_text('Split settings', exact=True).click()
        page.get_by_label('Random seed', exact=True).fill('19')
        playwright.expect(page.get_by_role('button', name='Freeze dataset')).to_be_disabled()
        page.get_by_role('button', name='Check dataset', exact=True).click()
        playwright.expect(page.locator('.training-checks')).to_contain_text('Ready to freeze')
        page.get_by_label('I reviewed shared cohorts, duplicates and permitted use of these training data.').check()
        page.get_by_role('button', name='Freeze dataset', exact=True).click()
        playwright.expect(page.get_by_label('Dataset version')).to_contain_text('5 train / 2 validation / 2 test')
        page.get_by_text('Cross-validation plan', exact=True).click()
        page.get_by_role('button', name='Preview grouped folds', exact=True).click()
        playwright.expect(page.locator('#trainingPanel')).to_contain_text('3 folds · 2 final-test examples kept separate')
        with page.expect_download() as downloaded:
            page.get_by_role('button', name='Download fold plan', exact=True).click()
        plan = json.loads(Path(downloaded.value.path()).read_text())
        assert not plan['final_test_evaluated']
        for fold in plan['folds']:
            assert all(set(plan['final_test_ids']).isdisjoint(ids) for ids in fold['example_ids'].values())
        assert not store.get(project_id)['runs']
        for width in (390, 1360):
            page.set_viewport_size({'width': width, 'height': 950})
            assert page.evaluate('document.documentElement.scrollWidth <= innerWidth + 1')
        assert not errors
        browser.close()


def test_catalogue_paging_selection_and_categories(models_server, monkeypatch):
    playwright = pytest.importorskip('playwright.sync_api')
    port, accounts, _ = models_server
    records = [{'paper_id': f'P{i}', 'title': f'Paper {i:03d}', 'topic_label': 'VAR biology' if i < 65 else 'Other biology'} for i in range(75)]
    monkeypatch.setattr(web_chat, 'library_catalog', lambda: tuple(records))
    headers = headers_for(port, accounts)
    result = request(port, '/api/training?catalogue=&topic=VAR%20biology&offset=60', headers=headers)[1]
    assert result['total'] == 65 and len(result['items']) == 5
    assert request(port, '/api/training?catalogue=&offset=-1', headers=headers)[0] == 400
    base = f'http://127.0.0.1:{port}'
    with playwright.sync_playwright() as p:
        browser = p.chromium.launch(); context = browser_context(browser, base, accounts)
        page = context.new_page(); errors = []
        page.on('pageerror', lambda e: errors.append(str(e)))
        page.goto(base + '/training')
        page.get_by_role('button', name='New', exact=True).click()
        page.get_by_label('Name', exact=True).fill('Paper picker')
        page.get_by_role('button', name='Create', exact=True).click()
        page.get_by_text('Choose papers', exact=True).click()
        page.get_by_label('Paper category', exact=True).select_option(label='VAR biology')
        playwright.expect(page.locator('#trainingPanel')).to_contain_text('1–60 of 65 papers')
        page.get_by_label('Paper 000', exact=True).check()
        page.get_by_role('button', name='Next results', exact=True).click()
        playwright.expect(page.locator('#trainingPanel')).to_contain_text('61–65 of 65 papers')
        playwright.expect(page.get_by_role('button', name='Next results')).to_be_disabled()
        page.get_by_label('Paper 064', exact=True).check()
        page.get_by_label('Search library for training', exact=True).fill('Paper 000')
        playwright.expect(page.get_by_label('Paper 000', exact=True)).to_be_checked()
        playwright.expect(page.locator('#trainingPanel')).to_contain_text('2 selected')
        page.get_by_role('button', name='Clear selection', exact=True).click()
        playwright.expect(page.get_by_role('button', name='Add selected papers')).to_be_disabled()
        page.get_by_label('Search library for training', exact=True).fill('nothing-matches')
        playwright.expect(page.locator('#trainingPanel')).to_contain_text('No matching papers.')
        assert not errors
        browser.close()
