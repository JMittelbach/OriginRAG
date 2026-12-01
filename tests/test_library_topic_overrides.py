import json

import pytest

from originrag.library_topic_overrides import apply_library_topic_overrides


def save(path, members, label='Curated collection'):
    path.write_text(json.dumps({'version': 1, 'groups': [
        {'id': 'curated_example', 'label': label, 'paper_ids': members}
    ]}))


def test_overrides_are_opt_in_exclusive_and_do_not_change_records(tmp_path):
    path = tmp_path / 'library_topic_overrides.json'
    source = ({'paper_id': 'A', 'topic': 'auto', 'topic_label': 'Automatic'},
              {'paper_id': 'B', 'topic': 'other', 'topic_label': 'Other'})
    assert apply_library_topic_overrides(source, path) == source
    save(path, ['A', 'A', 'UNKNOWN'])
    result = apply_library_topic_overrides(source, path)
    assert len(result) == 2
    assert result[0]['topic'] == 'curated_example'
    assert result[0]['topic_curated'] is True
    assert result[1] == source[1]
    assert source[0]['topic'] == 'auto'
    save(path, ['B'], 'Updated')
    refreshed = apply_library_topic_overrides(source, path)
    assert refreshed[0] == source[0]
    assert refreshed[1]['topic_label'] == 'Updated'
    path.unlink()
    assert apply_library_topic_overrides(source, path) == source


@pytest.mark.parametrize('content', [
    '{broken', '[]', '{"version": 2, "groups": []}',
    json.dumps({'version': 1, 'groups': [{'id': 'auto', 'label': 'Bad', 'paper_ids': ['A']}]}),
    json.dumps({'version': 1, 'groups': [
        {'id': 'curated_one', 'label': 'One', 'paper_ids': ['A']},
        {'id': 'curated_two', 'label': 'Two', 'paper_ids': ['A']}
    ]}),
])
def test_invalid_overrides_leave_automatic_categories_usable(tmp_path, content, caplog):
    path = tmp_path / 'library_topic_overrides.json'
    path.write_text(content)
    source = ({'paper_id': 'A', 'topic': 'auto', 'topic_label': 'Automatic'},)
    assert apply_library_topic_overrides(source, path) == source
    assert 'Ignoring invalid local topic overrides' in caplog.text


def test_web_catalogue_stats_and_filter_share_live_overrides(tmp_path):
    from test_web_chat import web_chat as web

    papers = tmp_path / 'papers.tsv'
    papers.write_text('paper_id\ttitle\nA\tStellar galaxies\nB\tBattery materials\n')
    args = (str(tmp_path / 'registry.tsv'), str(papers), str(tmp_path), str(tmp_path))
    original = web.library_catalog(*args)
    path = tmp_path / 'library_topic_overrides.json'
    save(path, ['A'])
    pinned = web.library_catalog(*args)
    stats = web.library_catalog_stats(pinned)
    assert sum(g['count'] for g in stats['groups']) == stats['total'] == 2
    assert next(g for g in stats['groups'] if g['group'] == 'curated_example')['count'] == 1
    page = web.search_library_catalog(scope='topic:curated_example', catalogue=pinned)
    assert [p['paper_id'] for p in page['items']] == ['A']
    assert web.search_library_catalog(scope='topic:unknown', catalogue=pinned)['total'] == 0
    assert all('topic_curated' not in p for p in original)
    assert all('topic' not in p for p in web.library_catalog(*args, for_chat=True))
    save(path, ['A', 'B'])
    assert web.search_library_catalog(scope='topic:curated_example', catalogue=web.library_catalog(*args))['total'] == 2
