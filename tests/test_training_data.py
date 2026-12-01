import copy
import math

import pytest

from originrag.training_data import classification_metrics, digest, freeze_dataset, messages, validate_example
from originrag.training_worker import encode_example


def dataset(count=9):
    sources, examples = {}, []
    for i in range(count):
        paper = f'P{i}'
        quote = f'The independent experiment number {i} measured a different protein.'
        sources[paper] = {'paper_id': paper, 'title': f'Independent protein study {i}',
                         'doi': f'10.1234/study{i}', 'group': f'cohort-{i}', 'reviewed_by': 'reviewer',
                         'pages': [{'page': 1, 'text': quote}], 'content_hash': digest(quote)}
        examples.append({'id': f'e{i}', 'question': f'What was measured in experiment {i}?',
                         'answer': f'A different protein was measured [P{i}, PDF p. 1].', 'label': i % 2,
                         'evidence': [{'paper_id': paper, 'page': 1, 'quote': quote}], 'reviewed_by': 'reviewer'})
    return {'id': 'a' * 32, 'revision': 1, 'examples': examples}, sources


def test_split_is_deterministic_complete_and_group_isolated():
    project, sources = dataset()
    first = freeze_dataset(project, sources)
    assert first == freeze_dataset(project, dict(reversed(list(sources.items()))))
    assert {e['id'] for rows in first['splits'].values() for e in rows} == {e['id'] for e in project['examples']}
    assignments = [{r['group'] for r in rows} for rows in first['splits'].values()]
    assert all(assignments)
    assert all(not a & b for i, a in enumerate(assignments) for b in assignments[i + 1:])
    assert first['manifest']['counts'] == {'train': 7, 'validation': 1, 'test': 1}


@pytest.mark.parametrize('field', ['group', 'doi', 'content_hash', 'title'])
def test_aliases_and_duplicates_cannot_cross_splits(field):
    project, sources = dataset()
    sources['P1'][field] = sources['P0'][field]
    manifest = freeze_dataset(project, sources)['manifest']
    assert manifest['groups']['P1'] == manifest['groups']['P0']


def test_multi_source_examples_and_repeated_questions_join_transitively():
    project, sources = dataset()
    project['examples'][0]['evidence'].append(project['examples'][1]['evidence'][0])
    project['examples'][1]['question'] = project['examples'][2]['question']
    groups = freeze_dataset(project, sources)['manifest']['groups']
    assert groups['P0'] == groups['P1'] == groups['P2']


def test_unreviewed_or_ungrouped_data_cannot_train():
    project, sources = dataset()
    project['examples'][0]['reviewed_by'] = None
    with pytest.raises(ValueError, match='human review'):
        freeze_dataset(project, sources)
    project['examples'][0]['reviewed_by'] = 'human'
    sources['P0']['group'] = ''
    with pytest.raises(ValueError, match='group'):
        freeze_dataset(project, sources)


def test_not_enough_independent_groups_is_blocked():
    project, sources = dataset(3)
    sources['P0']['group'] = sources['P1']['group']
    with pytest.raises(ValueError, match='three independent'):
        freeze_dataset(project, sources)


def test_quote_validation_keeps_scientific_characters_and_checks_page():
    project, sources = dataset()
    sources['P0']['pages'] = [{'page': 3, 'text': 'Measured CIDRα1 and β-domain expression.\nNo causal effect.'}]
    example = copy.deepcopy(project['examples'][0])
    example['evidence'] = [{'paper_id': 'P0', 'page': 3, 'quote': 'CIDRα1 and β-domain expression.'}]
    assert validate_example(example, sources)['evidence'][0]['page'] == 3
    for wrong in [{'paper_id': 'P0', 'page': 1, 'quote': 'CIDRα1'},
                  {'paper_id': 'P0', 'page': 3, 'quote': 'CIDRa1'},
                  {'paper_id': 'other', 'page': 3, 'quote': 'Measured'}]:
        with pytest.raises(ValueError):
            validate_example({**example, 'evidence': [wrong]}, sources)


def test_previous_holdout_never_moves_when_seed_or_ratios_change():
    project, sources = dataset()
    first = freeze_dataset(project, sources)
    second = freeze_dataset(project, sources, seed=1, validation=25, test=25,
                            previous=[first['manifest']])
    assert first['manifest']['groups'] == second['manifest']['groups']
    by_split = {}
    for paper, value in first['manifest']['groups'].items():
        by_split[value['split']] = paper
    sources[by_split['train']]['group'] = sources[by_split['test']]['group']
    with pytest.raises(ValueError, match='previously separated'):
        freeze_dataset(project, sources, previous=[first['manifest']])


def test_reintroduced_question_retains_holdout_after_old_example_removed():
    project, sources = dataset()
    first = freeze_dataset(project, sources)
    old_id = first['splits']['test'][0]['id']
    old = next(e for e in project['examples'] if e['id'] == old_id)
    project['examples'].remove(old)
    sources['NEW'] = {'paper_id': 'NEW', 'title': 'Different report', 'doi': '10.4567/new',
        'group': 'new-study', 'reviewed_by': 'human', 'content_hash': digest('new text'),
        'pages': [{'page': 1, 'text': 'A new supporting source.'}]}
    project['examples'].append({**old, 'id': 'replacement', 'question': old['question'].upper() + ' !!',
        'answer': 'New answer [NEW, PDF p. 1].',
        'evidence': [{'paper_id': 'NEW', 'page': 1, 'quote': 'A new supporting source.'}]})
    frozen = freeze_dataset(project, sources, seed=99, previous=[first['manifest']])
    assert frozen['manifest']['groups']['NEW']['split'] == 'test'


def test_doi_url_and_bare_doi_join_sources():
    project, sources = dataset()
    sources['P0']['doi'] = 'https://doi.org/10.1234/study1'
    groups = freeze_dataset(project, sources)['manifest']['groups']
    assert groups['P0'] == groups['P1']


@pytest.mark.parametrize('kwargs', [{'seed': True}, {'seed': -1}, {'validation': 0}, {'test': 31}, {'test': 30, 'validation': 30}])
def test_invalid_split_settings(kwargs):
    project, sources = dataset()
    with pytest.raises(ValueError):
        freeze_dataset(project, sources, **kwargs)


def test_auc_uses_tie_aware_ranking_and_handles_single_class():
    assert classification_metrics([0, 1], [.2, .8])['roc_auc'] == 1
    assert classification_metrics([0, 1], [.8, .2])['roc_auc'] == 0
    assert classification_metrics([0, 1], [.5, .5])['roc_auc'] == .5
    assert classification_metrics([1, 1], [.4, .6])['roc_auc'] is None
    assert classification_metrics([0, 1, 0, 1], [.1, .7, .7, .9])['roc_auc'] == .875


@pytest.mark.parametrize('labels,scores', [([0], [math.nan]), ([0], [math.inf]), ([True], [.5]),
                                        ([0], [2]), ([None], [.2]), ([0], []), ([], [])])
def test_invalid_classification_input(labels, scores):
    with pytest.raises(ValueError):
        classification_metrics(labels, scores)


class Tokenizer:
    def apply_chat_template(self, messages, **kwargs):
        return [1, 2, 3] if len(messages) == 2 else [1, 2, 3, 4, 5]


def test_answer_only_loss_and_no_silent_truncation():
    project, sources = dataset()
    row = {'id': 'x', 'messages': messages(project['examples'][0], sources)}
    encoded = encode_example(Tokenizer(), row, 5)
    assert encoded['labels'] == [-100, -100, -100, 4, 5]
    assert encoded['answer_tokens'] == 2
    with pytest.raises(ValueError, match='not truncated'):
        encode_example(Tokenizer(), row, 4)
    class BadTokenizer(Tokenizer):
        def apply_chat_template(self, messages, **kwargs):
            return [1, 2, 3] if len(messages) == 2 else [6, 7, 8, 9]
    with pytest.raises(ValueError, match='safely mask'):
        encode_example(BadTokenizer(), row, 10)
