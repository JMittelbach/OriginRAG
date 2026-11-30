import json
from contextlib import nullcontext
from types import SimpleNamespace

import pytest

from originrag.analysis.dialogue import general_request, general_prompt, help_request, discussed_papers_request
from originrag.analysis.context_budget import estimate_prompt_tokens
from scripts import web_chat as web


@pytest.mark.parametrize('message', [
    'Explain association versus causation in general terms, without searching papers.',
    'Erklär mir ganz allgemein, was ein Odds Ratio ist, ohne Literatursuche.',
    'Just help me rewrite this sentence, do not search: This study prove that our results is good.',
    'Please translate this paragraph: We measured the cells twice.',
])
def test_explicit_general_or_writing_request_needs_no_corpus(message):
    assert general_request(message)


@pytest.mark.parametrize('message', [
    'What did this paper find in general?',
    'Find papers about general intelligence.',
    'What is the evidence for antigenic switching?',
    'Back to the paper: what are the findings?',
    'Give me the DOI of the article.',
    'Explain how the authors defined the cohorts.',
    'Please rewrite this paper and give citations.',
    'Search the web for papers about causal inference.',
])
def test_general_conversation_does_not_override_research_intent(message):
    assert not general_request(message, previous_general=True)


@pytest.mark.parametrize('message', ['Make that shorter, with a simple example.', 'Make it less confident.',
                                     'Can you explain that more simply?', 'Bitte kürzer!',
                                     'Can you give me a simple example?',
                                     'Now make that explanation two sentences in German.',
                                     'Could you show me a practical example?',
                                     'Jetzt erklär mir das bitte einfacher.'])
def test_followup_keeps_the_general_reply_not_the_previous_paper(message):
    assert general_request(message, previous_general=True)
    assert not general_request(message)


def test_help_and_chat_recall_are_not_source_searches():
    assert help_request('Hi! What can you help me with?')
    assert help_request('Hello')
    assert not help_request('What can you find about malaria?')
    assert discussed_papers_request('Which papers have we discussed in this chat?')
    assert not discussed_papers_request('Which papers discussed gametocytes?')


def test_general_memory_is_bounded_and_does_not_claim_source_access():
    history = [('Explain probability.', 'A long answer. ' * 300)] * 100
    prompt, compacted = general_prompt('Make that simpler.', history, 4096, 1000)
    assert compacted and len(history) == 100
    assert estimate_prompt_tokens(prompt) + 1000 + 128 <= 4096
    assert 'NOT a library search or paper reading' in prompt
    assert json.loads(prompt.split('\n', 1)[1])['question'] == 'Make that simpler.'
    with pytest.raises(ValueError, match='context'):
        general_prompt('Long question. ' * 5000, [], 2048, 500)


@pytest.fixture
def chat(tmp_path, monkeypatch):
    catalogue = [dict(paper_id='A', title='A study of sensors', author='Smith', year='2024',
                      doi='10.1234/a', doi_url='https://doi.org/10.1234/a', searchable=True)]
    monkeypatch.setattr(web, 'library_catalog', lambda *a, **kw: catalogue)
    monkeypatch.setattr(web, 'manager_for', lambda *a: SimpleNamespace(session=lambda: nullcontext(None)))
    monkeypatch.setattr(web.ask_corpus, 'effective_model_context', lambda *a, **kw: 4096)
    monkeypatch.setattr(web.ask_corpus, 'run_question', lambda *a, **kw: pytest.fail('Unexpected corpus search'))
    prompts=[]
    def generate(prompt, **kw):
        prompts.append(json.loads(prompt.split('\n', 1)[1]))
        return SimpleNamespace(llm_result=SimpleNamespace(answer='An explanation without citations.', error=None))
    monkeypatch.setattr(web.ask_corpus, 'generate_answer_with_backend', generate)
    app=web.WebChatApp(web.WebChatSettings(), tmp_path/'sessions')
    return app, prompts, catalogue


def test_general_interlude_reload_and_return_preserve_paper_scope(chat, monkeypatch):
    import time
    app, prompts, papers=chat
    app.save_discovery_turn(app.session_dir, 'Discuss Smith (2024)', dict(task='paper_discussion', paper_id='A',
                           answer='A measured finding.', sources=papers), time.monotonic())
    result=app.run_turn('Explain probability in general terms, without searching papers.', {})
    assert result['task']=='general_chat' and result['sources']==[]
    assert prompts[-1]['conversation']==[]
    app.load_session(str(app.session_dir))
    result=app.run_turn('Make that shorter.', {})
    assert len(prompts[-1]['conversation'])==1
    assert 'measured finding' not in json.dumps(prompts[-1])
    recalled=app.run_turn('Which papers have we discussed in this chat?', {})
    assert recalled['task']=='chat_history' and 'A study of sensors' in recalled['answer']
    assert len(prompts)==2
    monkeypatch.setattr(app, 'discuss', lambda session, message, settings, paper_id, *a, **kw: dict(paper_id=paper_id))
    assert app.run_turn('Back to the paper: what did they measure?', {})['paper_id']=='A'
    result=app.run_turn('Give me the title and DOI again.', {})
    assert result['source_scope']=='metadata' and '10.1234/a' in result['answer']
    assert len(prompts)==2


def test_no_cross_chat_memory_and_help_does_not_call_model(chat):
    app,prompts,_=chat
    assert app.run_turn('Hi! What can you help me with?', {})['source_scope']=='help'
    assert not prompts
    app.reset()
    assert 'not discussed' in app.run_turn('Which papers have we discussed in this chat?', {})['answer']


def test_recap_reads_this_chat_instead_of_searching_the_corpus(chat):
    app, prompts, _ = chat
    app.run_turn('Explain probability in general terms.', {})
    result = app.run_turn('What have we discussed in this chat so far?', {})
    assert result['task'] == 'chat_history'
    assert 'Explain probability' in result['answer']
    assert len(prompts) == 1
    app.reset()
    assert 'no earlier questions' in app.run_turn('What have we discussed in this chat so far?', {})['answer']


def test_general_reply_keeps_configured_runner_context_but_bounds_prompt(chat, monkeypatch):
    app, _, _ = chat
    monkeypatch.setattr(web.ask_corpus, 'effective_model_context', lambda *a, **kw: 65536)
    def generate(prompt, **options):
        assert options['num_ctx'] == 65536
        assert estimate_prompt_tokens(prompt) + options['num_predict'] + 128 <= 16384
        return SimpleNamespace(llm_result=SimpleNamespace(answer='A concise explanation.', error=None))
    monkeypatch.setattr(web.ask_corpus, 'generate_answer_with_backend', generate)
    assert app.run_turn('Explain uncertainty in general terms.', {})['task'] == 'general_chat'


def test_failed_general_reply_keeps_retry_on_same_route(chat, monkeypatch):
    app, _, _=chat
    monkeypatch.setattr(web.ask_corpus,'generate_answer_with_backend',lambda *a,**kw:
        SimpleNamespace(llm_result=SimpleNamespace(answer='',error='timeout')))
    failed=app.run_turn('Explain probability in general terms.',{})
    assert failed['discussion_failed'] and failed['task']=='general_chat'
    received=[]
    def success(prompt, **kw):
        received.append(json.loads(prompt.split('\n',1)[1]))
        return SimpleNamespace(llm_result=SimpleNamespace(answer='Probability measures uncertainty.', error=None))
    app.load_session(str(app.session_dir))
    monkeypatch.setattr(web.ask_corpus, 'generate_answer_with_backend', success)
    result=app.run_turn('Try again.', {})
    assert not result['discussion_failed']
    assert received[-1]['question']=='Explain probability in general terms.'
    assert received[-1]['conversation'][0][1]==''


def test_long_general_history_reports_bounded_memory_without_removing_messages(chat):
    import time
    app,prompts,_=chat
    for i in range(36):
        app.save_discovery_turn(app.session_dir, f'Explain probability in general terms, example {i}',
            dict(task='general_chat',answer=f'A probability example {i}',sources=[]),time.monotonic())
    result=app.run_turn('Make that simpler.', {})
    assert result['history_compacted']
    assert len(prompts[-1]['conversation'])<=32
    assert len(web.read_session_turns(app.session_dir))==37


def test_general_chat_can_be_cancelled_without_saving_a_fake_reply(chat, monkeypatch):
    from originrag.cancellation import Cancellation, TurnCancelled, cancellation_scope
    app,_,_=chat
    token=Cancellation()
    def generate(*a,**kw):
        token.cancel()
        return SimpleNamespace(llm_result=SimpleNamespace(answer='Do not save me',error=None))
    monkeypatch.setattr(web.ask_corpus,'generate_answer_with_backend',generate)
    with pytest.raises(TurnCancelled), cancellation_scope(token):
        app.run_turn('Explain probability in general terms.',{})
    assert not web.read_session_turns(app.session_dir)


def test_explicit_new_general_topic_does_not_inherit_old_conversation(chat):
    app,prompts,_=chat
    app.run_turn('Explain probability in general terms.',{})
    app.run_turn('New topic: explain reinforcement learning in general terms.',{})
    assert prompts[-1]['conversation']==[]


def test_metadata_shortcut_keeps_displayed_choices_for_next_selection(chat, monkeypatch):
    import time
    app,_,papers=chat
    papers.append({**papers[0],'paper_id':'B','title':'Another study','doi':'10.1234/b'})
    app.save_discovery_turn(app.session_dir,'Read the first paper',dict(
        task='paper_discussion', paper_id='A', answer='An earlier summary', sources=papers[:1],
        reading_choices=papers),time.monotonic())
    result=app.run_turn('Give me its title and DOI.',{})
    assert result['reading_choices']==papers
    app.load_session(str(app.session_dir))
    monkeypatch.setattr(app,'discuss',lambda session,q,settings,paper_id,*a,**kw: {'paper_id':paper_id})
    assert app.run_turn('Summarize the second paper.',{})['paper_id']=='B'


@pytest.mark.parametrize('question', ['Which countries were the cohorts from?',
                                    'Where were the samples collected?',
                                    'What were the exclusion criteria?',
                                    'What does that tell us, and what can we not conclude? Two bullet points please.',
                                    'What can we infer from that?',
                                    'Danke, jetzt bitte die Kernaussage auf Deutsch in einem Satz.',
                                    'Just the main takeaway in one sentence, please.',
                                    'Please quote the relevant methods sentences so I can check that myself.',
                                    'Make that shorter.', 'Explain that again.', 'Please rephrase it.'])
def test_implicit_design_followup_retains_paper_after_reload(chat, monkeypatch, question):
    import time
    app, _, papers = chat
    app.save_discovery_turn(app.session_dir, 'Summarize this paper briefly.', dict(
        task='paper_discussion', paper_id='A', answer='The experiment found a difference.', sources=papers),
        time.monotonic())
    app.load_session(str(app.session_dir))
    monkeypatch.setattr(app, 'discuss', lambda session, q, settings, paper_id, *a, **kw: {'paper_id': paper_id})
    assert app.run_turn(question, {})['paper_id'] == 'A'


@pytest.mark.parametrize('question', [
    'Back to the first paper from that list: what was its title and DOI?',
    'Zurück zum ersten Paper aus der Liste: bitte die DOI.',
])
def test_return_to_displayed_list_is_not_order_first_discussed(chat, monkeypatch, question):
    import time
    app, _, papers = chat
    papers.append({**papers[0], 'paper_id': 'B', 'title': 'Another study', 'doi': '10.1234/b'})
    app.save_discovery_turn(app.session_dir, 'List two papers.', dict(
        task='sources', answer='1. Sensors\n2. Another study', sources=papers), time.monotonic())
    app.save_discovery_turn(app.session_dir, 'Read the second one.', dict(
        task='paper_discussion', paper_id='B', answer='A finding.', sources=papers[1:],
        reading_choices=papers), time.monotonic())
    app.load_session(str(app.session_dir))
    monkeypatch.setattr(app, 'discuss', lambda *a, **kw: pytest.fail('Metadata needs no model call'))
    result = app.run_turn(question, {})
    assert result['paper_id'] == 'A'
    assert '10.1234/a' in result['answer']
    assert [p['paper_id'] for p in result['reading_choices']] == ['A', 'B']


def test_show_named_paper_returns_identity_without_a_model_call(chat):
    app, prompts, _ = chat
    result = app.run_turn('Show me the paper titled A study of sensors.', {})
    assert result['source_scope'] == 'metadata'
    assert result['paper_id'] == 'A' and '10.1234/a' in result['answer']
    assert not prompts


@pytest.mark.parametrize('question,expected', [
    ('Give me just the DOI of that paper, please.', '10.1234/a'),
    ('What is its DOI?', '10.1234/a'),
    ('Back to the paper: give me just its DOI.', '10.1234/a'),
    ('Bitte nur die DOI.', '10.1234/a'),
    ('Show me the publication year.', '2024'),
    ('Who were the authors?', 'Recorded author: Smith. The full author list is not recorded here.'),
])
def test_identity_questions_do_not_read_full_text_or_generate(chat, monkeypatch, question, expected):
    from originrag.discovery.reading import metadata_request
    if expected is None:
        assert not metadata_request(question)
        return
    import time
    app, prompts, papers = chat
    app.save_discovery_turn(app.session_dir, 'Discuss this paper', dict(task='paper_discussion', paper_id='A',
        sources=papers, answer='A finding.'), time.monotonic())
    monkeypatch.setattr(app, 'discuss', lambda *a, **kw: pytest.fail('Metadata needs no model call'))
    result = app.run_turn(question, {})
    assert result['source_scope'] == 'metadata'
    assert result['answer'] == expected
    assert not prompts


def test_identity_prefers_full_authors_and_does_not_invent_missing_metadata():
    from originrag.discovery.reading import metadata_answer
    paper = dict(author='Smith', authors='Smith, Lee', full_authors='A. Smith; B. Lee')
    assert metadata_answer('Who were the authors?', [paper]) == 'A. Smith; B. Lee'
    assert metadata_answer('Just the DOI.', [paper]) == 'DOI not recorded.'


def test_standalone_rewriting_does_not_inherit_unrelated_chat_details(chat):
    app, prompts, _ = chat
    app.run_turn('Explain experiments in general terms.', {})
    question = 'Please rewrite this sentence: We measured expression but did not establish causation.'
    app.run_turn(question, {})
    assert prompts[-1]['question'] == question
    assert prompts[-1]['conversation'] == []


def test_language_request_is_explicit_in_general_and_abstract_prompts():
    from originrag.discovery.reading import reading_prompt
    q = 'Please explain that in German in two sentences.'
    general, _ = general_prompt(q, [], 4096, 600)
    abstract, _ = reading_prompt(q, [{'title': 'A study', 'abstract': 'A result.'}], [], 4096, 600)
    for prompt in (general, abstract):
        assert 'Write the entire reply in German' in json.loads(prompt.split('\n', 1)[1])['response_language']


@pytest.mark.parametrize('question', [
    'In general, explain necessity versus sufficiency using an everyday example. Do not search papers.',
    "Explain selection bias. Don't search the web.",
    'Erkläre mir Zufall. Suche bitte nicht im Web.',
])
def test_negated_search_is_not_a_request_for_retrieval(question):
    assert general_request(question)


@pytest.mark.parametrize('question', [
    'Do not search the web. What did this paper measure?',
    'Do not search the web. What did they measure?',
    'Do not search the web. Summarize their methods.',
])
def test_search_prohibition_does_not_erase_existing_paper_focus(question):
    assert not general_request(question, previous_paper=True)


def test_rewriting_the_authors_claim_keeps_the_article_as_evidence():
    question = 'Can I write this: They proved no effect. If not, rewrite it conservatively.'
    assert not general_request(question, previous_paper=True)
    assert general_request(question, previous_paper=False)
    assert general_request('New topic: Please rewrite this sentence: They arrived late.', previous_paper=True)
