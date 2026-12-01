import copy
import json
from pathlib import Path

import pytest

from originrag.training_data import digest
from originrag.training_store import TrainingConflict, TrainingStore
from test_training_data import dataset


@pytest.fixture
def training_project(tmp_path):
    store = TrainingStore(tmp_path / 'private')
    extraction = tmp_path / 'extracted'
    extraction.mkdir()
    project, sources = dataset()
    catalogue = list(sources.values())
    for source in sources.values():
        (extraction / (source['paper_id'] + '.json')).write_text(json.dumps(source))
    project_id = store.change({'action': 'create', 'name': 'Private biology'}, reviewer='owner')
    def change(action, **fields):
        return store.change({'action': action, 'project_id': project_id,
                             'revision': store.get(project_id)['revision'], **fields},
                            reviewer='owner', catalogue=catalogue, extraction_dir=extraction)
    change('add_sources', paper_ids=list(sources))
    for source in sources.values():
        change('review_source', paper_id=source['paper_id'], group=source['group'], confirmed=True)
    change('import_examples', examples=[{k: v for k, v in e.items() if k not in ('id', 'reviewed_by')}
                                       for e in project['examples']])
    for e in store.get(project_id)['examples']:
        change('review_example', example_id=e['id'], confirmed=True)
    return store, project_id, change, catalogue, extraction


def test_snapshots_are_immutable_and_edits_require_new_review(training_project):
    store, project_id, change, _, _ = training_project
    change('freeze', confirmed=True)
    before = store.get(project_id)
    snapshot_id = before['snapshots'][0]['id']
    frozen = store.snapshot(project_id, snapshot_id)
    check = copy.deepcopy(frozen)
    claimed = check['manifest'].pop('hash')
    assert digest(check) == claimed
    edited = before['examples'][0]
    edited['answer'] = 'A newly checked answer.'
    change('save_example', example=edited)
    assert not store.get(project_id)['examples'][-1]['reviewed_by']
    assert store.snapshot(project_id, snapshot_id) == frozen
    assert all('pages' not in s for s in before['sources'])
    assert store.source(project_id, 'P0')['pages']
    with pytest.raises(ValueError, match='human review'):
        change('freeze', confirmed=True)


def test_stale_revision_and_cross_workspace_access(training_project, tmp_path):
    store, project_id, change, _, _ = training_project
    with pytest.raises(TrainingConflict):
        store.change({'action': 'freeze', 'project_id': project_id, 'revision': 0, 'confirmed': True}, reviewer='owner')
    other = TrainingStore(tmp_path / 'another-user')
    with pytest.raises(ValueError, match='not found'):
        other.get(project_id)
    with pytest.raises(ValueError, match='Invalid'):
        store.get('../secret')


def test_multi_source_import_rolls_back_on_any_failure(training_project):
    store, project_id, change, catalogue, extraction = training_project
    before = store.get(project_id)
    source = {'paper_id': 'NEW', 'title': 'New', 'pages': [{'page': 1, 'text': 'Unique content'}]}
    catalogue.append(source)
    (extraction / 'NEW.json').write_text(json.dumps(source))
    with pytest.raises(ValueError):
        change('add_sources', paper_ids=['NEW', '../bad'])
    assert store.get(project_id) == before
    bad = {'question': 'Test?', 'answer': 'Claim', 'evidence': [{'paper_id': 'P0', 'page': 1, 'quote': 'invented'}]}
    with pytest.raises(ValueError, match='does not match'):
        change('import_examples', examples=[bad])
    assert store.get(project_id) == before


def test_source_symlink_outside_extraction_is_rejected(training_project, tmp_path):
    store, project_id, change, catalogue, extraction = training_project
    catalogue.append({'paper_id': 'EXTERNAL', 'title': 'No'})
    outside = tmp_path / 'external.json'
    outside.write_text(json.dumps({'paper_id': 'EXTERNAL', 'pages': [{'page': 1, 'text': 'secret'}]}))
    (extraction / 'EXTERNAL.json').symlink_to(outside)
    with pytest.raises(ValueError):
        change('add_sources', paper_ids=['EXTERNAL'])


def test_frozen_export_cannot_be_read_from_other_project(training_project):
    store, project_id, change, _, _ = training_project
    change('freeze', confirmed=True)
    snapshot_id = store.get(project_id)['snapshots'][0]['id']
    other = store.change({'action': 'create', 'name': 'Other'}, reviewer='owner')
    with pytest.raises(ValueError, match='not found'):
        store.snapshot(other, snapshot_id)
    assert Path(store.path).stat().st_mode & 0o077 == 0


def test_source_quota_is_atomic(training_project, monkeypatch):
    from originrag import training_store
    store, project, change, catalogue, extraction = training_project
    before = store.get(project)
    new = {'paper_id': 'NEW', 'title': 'New paper', 'pages': [{'page': 1, 'text': 'More source text'}]}
    catalogue.append(new)
    (extraction / 'NEW.json').write_text(json.dumps(new))
    monkeypatch.setattr(training_store, 'MAX_SOURCE_BYTES', 1)
    with pytest.raises(ValueError, match='128 MiB'):
        change('add_sources', paper_ids=['NEW'])
    assert store.get(project) == before


@pytest.mark.parametrize('evidence', [None, 1, 'passage', {}, []])
def test_malformed_evidence_is_rejected_without_partial_write(training_project, evidence):
    store, project, change, _, _ = training_project
    before = store.get(project)
    with pytest.raises(ValueError):
        change('save_example', example={'question': 'A question?', 'answer': 'An answer.', 'evidence': evidence})
    assert store.get(project) == before
