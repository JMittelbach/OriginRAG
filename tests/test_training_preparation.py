import json

import pytest

from originrag.training_settings import preparation_settings
from originrag.training_store import TrainingConflict, TrainingStore
from test_training_store import training_project as training_project


def test_preview_is_read_only_and_matches_frozen_split(training_project):
    store, project_id, change, _, _ = training_project
    before = store.get(project_id)
    report = store.prepare(project_id, before['revision'])
    assert report['ready_to_freeze'] and not report['blockers']
    assert report['split']['counts'] == {'train': 7, 'validation': 1, 'test': 1}
    assert report['split']['group_counts'] == report['split']['counts']
    assert not report['training_started'] and not report['tokenization_checked']
    assert store.get(project_id) == before
    assert 'messages' not in json.dumps(report)
    change('freeze', confirmed=True)
    manifest = store.get(project_id)['snapshots'][0]['manifest']
    assert manifest['counts'] == report['split']['counts']
    assert {p['paper_id']: p['split'] for p in report['split']['sources']} == {
        key: value['split'] for key, value in manifest['groups'].items()}


def test_saved_settings_survive_reopen_and_are_used_for_freeze(training_project):
    store, project_id, change, _, _ = training_project
    settings = {'seed': 147, 'validation': 25, 'test': 25, 'folds': 3,
                'model': 'local-qwen', 'options': {'steps': 35, 'context': 2048, 'rank': 8,
                    'learning_rate': 0.00005, 'accumulation': 8}}
    change('save_settings', settings=settings)
    store = TrainingStore(store.directory.parent)
    assert store.get(project_id)['settings'] == settings
    report = store.prepare(project_id, store.get(project_id)['revision'])
    assert report['split']['counts'] == {'train': 5, 'validation': 2, 'test': 2}
    change('freeze', confirmed=True)
    assert store.get(project_id)['snapshots'][0]['manifest']['seed'] == 147
    assert store.get(project_id)['runs'] == []


@pytest.mark.parametrize('bad', [None, [], {'model': '../\nsecret'}, {'folds': True}, {'folds': 11},
    {'validation': 30, 'test': 30}, {'seed': -1}, {'test': 15.0}, {'unknown': 1},
    {'options': {'learning_rate': float('nan')}}, {'options': {'rank': 1}}, {'options': {'context': 999999}}])
def test_invalid_settings_are_atomic(training_project, bad):
    store, project_id, change, _, _ = training_project
    before = store.get(project_id)
    with pytest.raises(ValueError):
        change('save_settings', settings=bad)
    assert store.get(project_id) == before


def test_preview_requires_current_revision_and_owner(training_project, tmp_path):
    store, project_id, change, _, _ = training_project
    revision = store.get(project_id)['revision']
    change('save_settings', settings={})
    with pytest.raises(TrainingConflict):
        store.prepare(project_id, revision)
    with pytest.raises(TrainingConflict):
        store.prepare(project_id, True)
    with pytest.raises(ValueError, match='not found'):
        TrainingStore(tmp_path / 'other').prepare(project_id, revision)


def test_empty_draft_reports_next_steps_and_never_approves_data(tmp_path):
    store = TrainingStore(tmp_path)
    project_id = store.change({'action': 'create', 'name': 'Empty'}, reviewer='local')
    report = store.prepare(project_id, 0)
    assert not report['ready_to_freeze'] and report['split'] is None
    assert {item['tab'] for item in report['blockers']} == {'sources', 'examples'}
    assert store.get(project_id)['revision'] == 0


def test_unreviewed_example_and_group_linking_block_preview(training_project):
    store, project_id, change, _, _ = training_project
    example = store.get(project_id)['examples'][0]
    change('save_example', example=example)
    report = store.prepare(project_id, store.get(project_id)['revision'])
    assert not report['ready_to_freeze']
    assert '1 examples' in report['blockers'][0]['message']
    change('review_example', example_id=example['id'], confirmed=True)
    for source in store.get(project_id)['sources']:
        change('review_source', paper_id=source['paper_id'], group='same cohort', confirmed=True)
    report = store.prepare(project_id, store.get(project_id)['revision'])
    assert not report['ready_to_freeze']
    assert 'three independent' in report['blockers'][0]['message']


def test_previous_holdout_boundaries_are_checked(training_project):
    store, project_id, change, _, _ = training_project
    change('freeze', confirmed=True)
    manifest = store.get(project_id)['snapshots'][0]['manifest']
    train = next(k for k, v in manifest['groups'].items() if v['split'] == 'train')
    test = next(k for k, v in manifest['groups'].items() if v['split'] == 'test')
    change('review_source', paper_id=test, group=store.source(project_id, train)['group'], confirmed=True)
    report = store.prepare(project_id, store.get(project_id)['revision'])
    assert not report['ready_to_freeze']
    assert 'previously separated' in report['blockers'][0]['message']


def test_unused_source_removal_preserves_frozen_versions(training_project):
    store, project_id, change, _, extraction = training_project
    change('freeze', confirmed=True)
    frozen = store.get(project_id)['snapshots']
    with pytest.raises(ValueError, match='cited by examples'):
        change('remove_source', paper_id='P0')
    example = next(e for e in store.get(project_id)['examples'] if e['evidence'][0]['paper_id'] == 'P0')
    change('remove_example', example_id=example['id'])
    report = store.prepare(project_id, store.get(project_id)['revision'])
    assert any('1 sources have no examples' in w for w in report['warnings'])
    change('remove_source', paper_id='P0')
    assert 'P0' not in {p['paper_id'] for p in store.get(project_id)['sources']}
    assert (extraction / 'P0.json').is_file()
    assert store.get(project_id)['snapshots'] == frozen


def test_defaults_and_technical_fixture_stay_explicit(training_project):
    store, project_id, change, _, _ = training_project
    assert store.get(project_id)['settings'] == preparation_settings({})
    with store.connect() as db:
        project = store._project(db, project_id)
        project['purpose'] = 'technical_preflight'
        db.execute('UPDATE projects SET state=? WHERE id=?', (json.dumps(project), project_id))
    report = store.prepare(project_id, project['revision'])
    assert any('Technical fixture' in w for w in report['warnings'])
    change('freeze', confirmed=True)
    assert store.get(project_id)['snapshots'][0]['manifest']['training_permitted'] is False
