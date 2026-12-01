import json
from pathlib import Path
import sys
import time

import pytest

from originrag import training_runtime as runtime
from test_training_store import training_project as training_project


@pytest.mark.parametrize('raw', [{'steps': True}, {'context': 1000000}, {'learning_rate': float('nan')},
                               {'learning_rate': -1}, {'rank': 0}, {'command': 'rm'}, []])
def test_settings_are_bounded(raw):
    with pytest.raises(ValueError):
        runtime.options(raw)


def test_jobs_require_opt_in_and_explicit_confirmation(training_project, monkeypatch, tmp_path):
    store, project, change, _, _ = training_project
    manager = runtime.TrainingRuntime(tmp_path)
    monkeypatch.delenv('ORIGINRAG_TRAINING_ENABLED', raising=False)
    with pytest.raises(ValueError, match='Confirm'):
        manager.start(store, project, {})
    with pytest.raises(ValueError, match='not enabled'):
        manager.start(store, project, {'confirmed': True})
    assert not store.get(project)['runs']


def test_technical_fixture_cannot_start_even_on_enabled_host(training_project, monkeypatch, tmp_path):
    store, project, change, _, _ = training_project
    with store.connect() as db:
        state = store._project(db, project)
        state['purpose'] = 'technical_preflight'
        db.execute('UPDATE projects SET state=? WHERE id=?', (json.dumps(state), project))
    change('freeze', confirmed=True)
    checkpoint = tmp_path / 'checkpoint'
    checkpoint.mkdir()
    (checkpoint / 'config.json').write_text('{}')
    monkeypatch.setenv('ORIGINRAG_TRAINING_ENABLED', '1')
    monkeypatch.setenv('ORIGINRAG_TRAINING_MODELS', json.dumps({'fixture': str(checkpoint)}))
    snapshot = store.get(project)['snapshots'][0]
    assert snapshot['manifest']['training_permitted'] is False
    manager = runtime.TrainingRuntime(tmp_path)
    for action in ('start', 'evaluate'):
        with pytest.raises(ValueError, match='technical preflight'):
            manager.start(store, project, {'action': action, 'confirmed': True, 'model': 'fixture', 'snapshot_id': snapshot['id']})
    assert manager.process is None and not store.get(project)['runs']


def test_real_subprocess_lifecycle_without_model_or_gpu(training_project, monkeypatch, tmp_path):
    store, project, change, _, _ = training_project
    change('freeze', confirmed=True)
    checkpoint = tmp_path / 'checkpoint'; checkpoint.mkdir(); (checkpoint / 'config.json').write_text('{}')
    (checkpoint / 'model.safetensors').write_bytes(b'test fixture only')
    monkeypatch.setenv('ORIGINRAG_TRAINING_ENABLED', '1')
    monkeypatch.setenv('ORIGINRAG_TRAINING_MODELS', json.dumps({'tiny-test': str(checkpoint)}))
    monkeypatch.setenv('ORIGINRAG_TRAINING_MIN_DISK_GB', '1')
    manager = runtime.TrainingRuntime(tmp_path)
    monkeypatch.setattr(manager, 'status', lambda **kw: {'backend': {'ready': True}})
    script = "import json,pathlib,sys,time;p=pathlib.Path(sys.argv[1]);time.sleep(.2);(p/'status.json').write_text(json.dumps({'state':'completed','step':1}))"
    monkeypatch.setattr(manager, 'command', lambda: [sys.executable, '-c', script])
    payload = {'confirmed': True, 'model': 'tiny-test', 'snapshot_id': store.get(project)['snapshots'][0]['id'], 'options': {'steps': 1}}
    run = manager.start(store, project, payload)
    folder = store.directory / 'runs' / run['id']
    spec = json.loads((folder / 'spec.json').read_text())
    assert set(spec['dataset']['splits']) == {'train', 'validation'}
    assert manager.environment()['HF_HUB_OFFLINE'] == '1'
    with pytest.raises(ValueError, match='already running'):
        manager.start(store, project, payload)
    manager.process.wait(timeout=10)
    assert store.get(project)['runs'][0]['progress']['state'] == 'completed'
    assert not (tmp_path / 'runtime/models/selection.json').exists()


def test_worker_crash_is_not_reported_as_success(training_project, monkeypatch, tmp_path):
    store, project, change, _, _ = training_project
    folder = store.directory / 'runs' / ('f' * 32); folder.mkdir(parents=True)
    runtime.atomic_json(folder / 'status.json', {'state': 'running'})
    class Process:
        def wait(self): return 137
    runtime.TrainingRuntime(tmp_path)._watch(Process(), folder)
    assert json.loads((folder / 'status.json').read_text())['state'] == 'failed'


def test_cancel_marker_is_scoped_to_owned_run(training_project, tmp_path):
    store, project, _, _, _ = training_project
    manager = runtime.TrainingRuntime(tmp_path)
    with pytest.raises(ValueError, match='not found'):
        manager.cancel(store, project, 'f' * 32)
    run = {'id': 'f' * 32, 'mode': 'train'}
    store.add_run(project, run)
    folder = store.directory / 'runs' / run['id']; folder.mkdir(parents=True)
    runtime.atomic_json(folder / 'status.json', {'state': 'running', 'updated': time.time()})
    manager.cancel(store, project, run['id'])
    assert (folder / 'cancel.json').is_file()


def test_training_roles_have_separate_allowlist(monkeypatch):
    from types import SimpleNamespace
    admin = SimpleNamespace(username='admin', role='admin')
    reader = SimpleNamespace(username='reader', role='user')
    monkeypatch.delenv('ORIGINRAG_TRAINING_USERS', raising=False)
    assert runtime.training_allowed(admin) and not runtime.training_allowed(reader)
    monkeypatch.setenv('ORIGINRAG_TRAINING_USERS', 'reader')
    assert runtime.training_allowed(reader) and not runtime.training_allowed(admin)


def test_auc_import_rejects_partial_or_wrong_holdout(training_project):
    store, project, change, _, _ = training_project
    change('freeze', confirmed=True)
    snap = store.get(project)['snapshots'][0]
    run = {'id': 'f' * 32, 'snapshot_id': snap['id'], 'dataset_hash': snap['manifest']['hash']}
    store.add_run(project, run)
    folder = store.directory / 'runs' / run['id']; folder.mkdir(parents=True)
    with pytest.raises(ValueError, match='exactly one'):
        runtime.import_scores(store, project, run['id'], [])
    frozen = store.snapshot(project, snap['id'])
    rows = [{'id': row['id'], 'baseline_score': .4, 'candidate_score': .7} for row in frozen['splits']['test']]
    report = runtime.import_scores(store, project, run['id'], rows)
    assert report['candidate']['n'] == len(rows)
    assert 'not verified' in report['origin']


def test_human_output_reviews_are_scoped_and_conflict_checked(training_project):
    from originrag.training_store import TrainingConflict
    store, project, change, _, _ = training_project
    change('freeze', confirmed=True)
    snap = store.get(project)['snapshots'][0]
    run = {'id': 'e' * 32, 'snapshot_id': snap['id'], 'dataset_hash': snap['manifest']['hash'], 'mode': 'evaluate'}
    store.add_run(project, run)
    folder = store.directory / 'runs' / run['id']; folder.mkdir(parents=True)
    runtime.atomic_json(folder / 'evaluation.json', {'rows': [{'id': 'answer1'}]})
    payload = {'run_id': run['id'], 'example_id': 'answer1', 'variant': 'candidate',
               'rating': 'partly_correct', 'note': 'Missed the cohort limitations.', 'reviews_revision': 0}
    result = runtime.review_output(store, project, payload, 'reviewer')
    assert result['review_summary']['candidate']['partly_correct'] == 1
    assert result['reviews']['answer1']['candidate']['reviewer'] == 'reviewer'
    with pytest.raises(TrainingConflict):
        runtime.review_output(store, project, payload, 'reviewer')
    with pytest.raises(ValueError):
        runtime.review_output(store, project, {**payload, 'example_id': 'other'}, 'reviewer')
