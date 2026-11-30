import json
import time
from contextlib import nullcontext
from types import SimpleNamespace

import pytest

from originrag.analysis.context_budget import estimate_prompt_tokens
from originrag.analysis.paper_comparison import comparison_prompt, comparison_scope, link_comparison_citations
from scripts import web_chat as web


def visits(*ids):
    return [dict(task='paper_discussion', paper_id=pid) for pid in ids]


@pytest.mark.parametrize('question', [
    'Compare the two papers we just discussed in a small table.',
    'Contrast these papers.', 'Compare both papers, please.',
    'Vergleiche die beiden Studien kurz.',
])
def test_pair_is_resolved_in_this_conversation_only(question):
    assert comparison_scope(question, visits('A', 'B'), {}) == ['A', 'B']
    assert comparison_scope(question, [], {}) == []
    assert comparison_scope(question, visits('A'), {}) == []


def test_ambiguous_history_is_not_silently_narrowed():
    assert comparison_scope('Compare both papers.', visits('A', 'B', 'C'), {}) == []
    assert comparison_scope('Compare the last two papers.', visits('A', 'B', 'A', 'C'), {}) == ['A', 'C']
    assert comparison_scope('Compare the two papers we just discussed.', visits('A', 'B', 'A', 'C'), {}) == ['A', 'C']


@pytest.mark.parametrize('question', [
    'Make that shorter, and compare the first paper with the third one.',
    'Compare these papers with the new sensor paper.',
    'Compare the two papers, or just summarize the second one.',
    'Compare both papers, but not the sensor paper.',
])
def test_new_or_contradictory_target_does_not_silently_reuse_old_pair(question):
    assert comparison_scope(question, visits('A', 'B', 'C'), {'comparison_paper_ids': ['A', 'B']}) == []


def test_pending_comparison_resolves_two_titles_without_changing_the_question():
    choices = [dict(paper_id=k, title=t) for k, t in [('A', 'Sensor calibration methods'),
        ('B', 'Climate measurement methods'), ('C', 'Forest sampling methods')]]
    previous = dict(pending_comparison_question='Compare both papers in two sentences.', comparison_choices=choices)
    assert comparison_scope('Sensor calibration methods and Climate measurement methods.', [], previous) == ['A', 'B']
    assert comparison_scope('Sensor calibration methods, but not Climate measurement methods.', [], previous) == []
    assert comparison_scope('Sensor calibration methods.', [], previous) == []
    assert comparison_scope('1 and 3', [], previous) == ['A', 'C']
    assert comparison_scope('2, 2', [], previous) == []
    assert comparison_scope('0 and 9', [], previous) == []


@pytest.mark.parametrize('question', [
    'Does either paper establish causality?', 'Make that shorter.', 'Was haben beide Studien nicht gemessen?',
])
def test_pair_followup_keeps_explicit_saved_scope(question):
    assert comparison_scope(question, visits('C'), {'comparison_paper_ids': ['A', 'B']}) == ['A', 'B']


@pytest.mark.parametrize('question', [
    'Compare treatment groups in this paper.', 'Compare microscopy and sequencing.',
    'Find other papers that compare these papers.', 'Compare these papers with DOI 10.1234/new.',
    'New topic: compare these papers.', 'Back to the first paper: what were the cohorts?',
    'Show me two papers online.',
    'Do not compare both papers.', "Don't compare these papers; open the first one.",
    'Vergleiche die beiden Studien nicht; fasse nur die erste zusammen.',
])
def test_unrelated_or_new_identity_does_not_inherit_pair(question):
    assert comparison_scope(question, visits('A', 'B'), {'comparison_paper_ids': ['A', 'B']}) is None


def readings():
    return [dict(paper_id=pid, title=title, doi='10.1234/'+pid, pages=[dict(page=page, text=text)], chunks=[])
            for pid, title, page, text in [
                ('A', 'Sensor survey', 2, 'In a survey, temperature correlated with resistance. No intervention was performed.'),
                ('B', 'Sensor experiment', 7, 'In a controlled laboratory experiment, heating changed resistance.')]]


def test_comparison_uses_original_text_and_keeps_page_ownership():
    original = readings()
    snapshot = json.dumps(original)
    info = {}
    prompt, _, records = comparison_prompt('Compare the two papers.', original,
        [('What happened?', 'Wrong earlier answer: the survey randomized people.')], 4096, 500, info)
    payload = json.loads(prompt.split('\n', 1)[1])
    assert [r['source_id'] for r in records] == ['P1', 'P2']
    assert 'randomized' not in json.dumps(payload['papers'])
    assert info['source_pages_by_paper'] == {'A': [2], 'B': [7]}
    assert 'Earlier answers may be wrong' in prompt
    assert estimate_prompt_tokens(prompt) + 628 <= 4096
    assert snapshot == json.dumps(original)
    linked = link_comparison_citations('Survey [P1 p. 2]. Experiment [P2 p. 7]. Wrong [P1 p. 7].', records)
    assert '/reader?paper_id=A&page=2' in linked
    assert '/reader?paper_id=B&page=7' in linked
    assert 'unverified page reference' in linked and 'paper_id=A&page=7' not in linked
    compound = link_comparison_citations('Finding [P1 p. 2, P2 p. 7].', records)
    assert '/reader?paper_id=A&page=2' in compound and '/reader?paper_id=B&page=7' in compound
    assert '[P1 p. 2, P2 p. 7]' not in compound


def test_indexed_chunks_are_not_labelled_full_text():
    articles = readings()
    for article in articles:
        article['chunks'] = [dict(page_start=p['page'], text=p['text']) for p in article.pop('pages')]
    info = {}
    comparison_prompt('Compare both papers.', articles, [], 4096, 400, info)
    assert info['source_scope'] == 'comparison_excerpts'


@pytest.mark.parametrize('citation', [
    '[P1, PDF p. 2; P2, PDF p. 7]', '[P1 p.2, P2 page 7]',
    '[p1 PDF page 2; p2, p. 7]',
])
def test_source_owned_links_accept_model_page_label_variants(citation):
    _, _, records = comparison_prompt('Compare both papers.', readings(), [], 4096, 400, {})
    linked = link_comparison_citations('Result ' + citation, records)
    assert linked.count('/reader?') == 2
    assert 'paper_id=A&page=2' in linked and 'paper_id=B&page=7' in linked
    assert link_comparison_citations(linked, records) == linked


def test_comparison_links_do_not_rewrite_code_or_validate_unknown_sources():
    _, _, records = comparison_prompt('Compare both papers.', readings(), [], 4096, 400, {})
    code = '`[P1, PDF p. 2]`\n```\n[P2 p. 7]\n```'
    assert link_comparison_citations(code, records) == code
    bad = link_comparison_citations('[P1, PDF p. 7; P9, PDF p. 2]', records)
    assert bad.count('unverified page reference') == 2 and '/reader?' not in bad


@pytest.mark.parametrize('window', [2048, 4096, 8192])
def test_long_articles_share_budget_and_keep_both_original_sources(window):
    articles = readings()
    for article in articles:
        article['pages'] *= 30
        article['pages'] += [dict(page=i+10, text=f'Sensor trial {i} has a measured result. '*15) for i in range(40)]
    history = [('Compare methods.', 'Prior answer. '*30)] * 100
    info = {}
    prompt, compacted, records = comparison_prompt('Which study intervened?', articles, history, window, 400, info)
    assert compacted
    assert all(r['excerpts'] for r in records)
    assert info['source_scope'] == 'comparison_excerpts'
    assert estimate_prompt_tokens(prompt) + 528 <= window
    for source, record in zip(articles, records):
        for part in record['excerpts']:
            assert any(part['page'] == p['page'] and part['text'] in ' '.join(p['text'].split()) for p in source['pages'])


def test_missing_unreadable_or_duplicate_source_does_not_become_one_paper_comparison():
    articles = readings()
    articles[1]['pages'] = []
    with pytest.raises(ValueError, match='no readable'):
        comparison_prompt('Compare both papers.', articles, [], 4096, 400, {})
    with pytest.raises(ValueError, match='different'):
        comparison_prompt('Compare both papers.', [articles[0], articles[0]], [], 4096, 400, {})
    with pytest.raises(ValueError, match='context'):
        comparison_prompt('word '*8000, readings(), [], 2048, 400, {})


def test_real_router_reads_pair_and_followup_after_reload_without_new_search(tmp_path, monkeypatch):
    from originrag.summaries import reading_card
    records = readings()
    monkeypatch.setattr(reading_card, 'load_paper', lambda pid, *a: (
        next(r for r in records if r['paper_id'] == pid),
        [dict(page_start=p['page'], text=p['text']) for p in next(r for r in records if r['paper_id'] == pid)['pages']]))
    monkeypatch.setattr(web, 'manager_for', lambda *a: SimpleNamespace(session=lambda: nullcontext(None)))
    monkeypatch.setattr(web.ask_corpus, 'effective_model_context', lambda *a, **kw: 4096)
    monkeypatch.setattr(web.ask_corpus, 'run_question', lambda *a, **kw: pytest.fail('Unexpected corpus search'))
    prompts = []
    def answer(prompt, **kw):
        prompts.append(json.loads(prompt.split('\n', 1)[1]))
        return SimpleNamespace(llm_result=SimpleNamespace(answer='Survey [P1 p. 2]. Experiment [P2 p. 7].', error=None))
    monkeypatch.setattr(web.ask_corpus, 'generate_answer_with_backend', answer)
    app = web.WebChatApp(web.WebChatSettings(chunks_dir=str(tmp_path/'chunks')), tmp_path/'sessions')
    for record in records:
        app.save_discovery_turn(app.session_dir, 'Open '+record['title'], dict(task='paper_discussion',
            paper_id=record['paper_id'], answer='Selected.', sources=[record]), time.monotonic())
    result = app.run_turn('Compare the two papers we just discussed in a small table.', {})
    assert result['comparison_paper_ids'] == ['A', 'B']
    assert {r['paper_id'] for r in result['sources']} == {'A', 'B'}
    assert all(p['excerpts'] for p in prompts[-1]['papers'])
    app.load_session(str(app.session_dir))
    again = app.run_turn('Does either paper establish causality?', {})
    assert again['comparison_paper_ids'] == ['A', 'B'] and len(prompts) == 2
    assert 'Compare the two papers' in json.dumps(prompts[-1]['conversation'])
    third = dict(paper_id='C', title='Forest calibration study')
    monkeypatch.setattr(web, 'library_catalog', lambda *a, **kw: records + [third])
    app.save_discovery_turn(app.session_dir, 'Open Forest calibration study.', dict(
        task='paper_discussion', paper_id='C', answer='Selected.', sources=[third]), time.monotonic())
    unclear = app.run_turn('Compare both papers in two sentences.', {})
    assert 'Which two papers' in unclear['answer'] and len(prompts) == 2
    assert len(unclear['comparison_choices']) == 3
    app.load_session(str(app.session_dir))
    resolved = app.run_turn('Sensor survey and Sensor experiment.', {})
    assert resolved['comparison_paper_ids'] == ['A', 'B'] and len(prompts) == 3
    assert 'Compare both papers in two sentences.' in prompts[-1]['question']
    assert 'Sensor survey and Sensor experiment.' in prompts[-1]['question']
    app.reset()
    missing = app.run_turn('Compare both papers.', {})
    assert 'Which two papers' in missing['answer'] and len(prompts) == 3
    for record in records:
        app.save_discovery_turn(app.session_dir, 'Open ' + record['title'], dict(task='paper_discussion',
            paper_id=record['paper_id'], answer='Selected.', sources=[record]), time.monotonic())
    before = len(web.read_session_turns(app.session_dir))
    for output, error in [('', None), ('Partial unfinished comparison', 'timeout')]:
        monkeypatch.setattr(web.ask_corpus, 'generate_answer_with_backend', lambda *a, **kw:
            SimpleNamespace(llm_result=SimpleNamespace(answer=output, error=error)))
        with pytest.raises(ValueError, match='did not finish'):
            app.run_turn('Compare both papers.', {})
        assert len(web.read_session_turns(app.session_dir)) == before
