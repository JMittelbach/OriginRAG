import copy

import pytest

from originrag.training_data import digest, freeze_dataset
from originrag.training_validation import cv_training_payload, grouped_cv_plan, verify_snapshot
from originrag.training_preflight import check_tokenization, main
from test_training_data import dataset


def frozen(count=12):
    project, sources = dataset(count)
    return freeze_dataset(project, sources)


def rehash(snapshot):
    snapshot['manifest'].pop('hash', None)
    snapshot['manifest']['hash'] = digest(snapshot)


def test_cv_keeps_final_test_separate_and_assesses_each_development_example_once():
    snapshot = frozen()
    plan = grouped_cv_plan(snapshot)
    assert plan == grouped_cv_plan(copy.deepcopy(snapshot))
    sealed = set(plan['final_test_ids'])
    development = {r['id'] for s in ('train', 'validation') for r in snapshot['splits'][s]}
    assessed = []
    for fold in plan['folds']:
        groups = list(map(set, fold['groups'].values()))
        assert all(groups)
        assert not any(a & b for i, a in enumerate(groups) for b in groups[i + 1:])
        ids = fold['example_ids']
        assert set().union(*map(set, ids.values())) == development
        assert not sealed & (set(ids['train']) | set(ids['validation']) | set(ids['assessment']))
        assessed.extend(ids['assessment'])
        payload = cv_training_payload(snapshot, plan, fold['fold'])
        assert set(payload['splits']) == {'train', 'validation'}
        exposed = {r['id'] for rows in payload['splits'].values() for r in rows}
        assert not exposed & (sealed | set(ids['assessment']))
    assert set(assessed) == development
    assert len(assessed) == len(development)
    assert not plan['final_test_evaluated']


def test_cv_keeps_all_examples_of_a_source_together():
    project, sources = dataset(12)
    second = copy.deepcopy(project['examples'][0])
    second.update(id='another', question='A second question about the first experiment?', answer='A distinct checked answer.')
    project['examples'].append(second)
    snapshot = freeze_dataset(project, sources)
    plan = grouped_cv_plan(snapshot)
    for fold in plan['folds']:
        for ids in fold['example_ids'].values():
            assert ('another' in ids) == ('e0' in ids)


def test_modified_cv_plan_is_rejected_even_after_rehash():
    snapshot = frozen()
    plan = grouped_cv_plan(snapshot)
    plan['folds'][0]['example_ids']['train'].append(plan['final_test_ids'][0])
    plan.pop('hash')
    plan['hash'] = digest(plan)
    with pytest.raises(ValueError, match='modified'):
        cv_training_payload(snapshot, plan, 1)


@pytest.mark.parametrize('settings', [{'folds': True}, {'folds': 1}, {'folds': 11}, {'seed': -1}])
def test_cv_rejects_invalid_settings(settings):
    with pytest.raises(ValueError):
        grouped_cv_plan(frozen(), **settings)


def test_cv_rejects_too_few_groups_and_warns_about_single_class():
    with pytest.raises(ValueError, match='Too few'):
        grouped_cv_plan(frozen(3))
    snapshot = frozen()
    for rows in snapshot['splits'].values():
        for row in rows:
            row['label'] = 1
    rehash(snapshot)
    assert sum('ROC-AUC' in w for w in grouped_cv_plan(snapshot)['warnings']) == 5


def test_rehashed_cross_split_leakage_and_duplicate_examples_are_rejected():
    snapshot = frozen()
    snapshot['splits']['test'].append(copy.deepcopy(snapshot['splits']['train'][0]))
    rehash(snapshot)
    with pytest.raises(ValueError, match='Duplicate'):
        verify_snapshot(snapshot)
    snapshot['splits']['test'][-1]['id'] = 'different-id'
    rehash(snapshot)
    with pytest.raises(ValueError, match='crosses'):
        verify_snapshot(snapshot)


def test_token_preflight_never_passes_test_examples_to_the_tokenizer(monkeypatch):
    from originrag import training_preflight
    snapshot = frozen()
    seen = []
    def encode(tokenizer, row, context):
        seen.append(row['id'])
        return {'input_ids': [1, 2], 'answer_tokens': 1}
    monkeypatch.setattr(training_preflight, 'encode_example', encode)
    _, report = check_tokenization(snapshot, object(), 4096)
    assert set(seen) == {r['id'] for s in ('train', 'validation') for r in snapshot['splits'][s]}
    assert report['test_tokenized'] is False
    assert report['truncated_examples'] == 0


def test_preflight_dataset_only_needs_no_model_and_creates_no_training_job(tmp_path):
    import json
    source = tmp_path / 'snapshot.json'
    source.write_text(json.dumps(frozen()))
    out = tmp_path / 'report'
    assert main(['--snapshot', str(source), '--output', str(out)]) == 0
    report = json.loads((out / 'preflight.json').read_text())
    assert report['passed'] and report['optimizer_steps'] == report['backward_calls'] == 0
    assert {p.name for p in out.iterdir()} == {'preflight.json', 'cv-plan.json'}
