import pytest

from originrag.analysis.chat_commands import acknowledgement, reading_selection, ReadingSelection
from originrag.analysis.chat import resolve_chat_task
from originrag.analysis.chat import model_requests_bibliography
from originrag.summaries.reading_card import summary_request
from originrag.library_presence import presence_language
from originrag.retrieval.quick_list import more_list_request, paper_list_request


@pytest.mark.parametrize("text,answer", [
    ("Thanks!", "You're welcome!"), ("Okay, thank you very much 😊", "You're welcome!"),
    ("Danke dir!", "Gern!"), ("Vielen Dank", "Gern!"),
    ("Merci beaucoup", "Avec plaisir !"), ("Gracias", "¡De nada!"),
    ("Thanks, now explain the methods", None), ("No thanks, I meant a different paper", None),
    ("Danke, aber welche Quellen belegen das?", None), ("Thanks for nothing", None),
    ("Yes", None), ("OK, do that", None),
])
def test_only_standalone_courtesies_skip_search(text, answer):
    assert acknowledgement(text) == answer


@pytest.mark.parametrize("question", [
    "Find three papers in my library on sensor calibration",
    "Find three papers on sensor calibration in our corpus",
    "Zeig mir drei Artikel aus meiner Bibliothek zu sensor calibration",
])
def test_local_list_keeps_requested_count_and_only_searches_topic(question):
    request = paper_list_request(question)
    assert (request.limit, request.topic) == (3, "sensor calibration")
    assert paper_list_request(question + " and explain their findings") is None


@pytest.mark.parametrize("text,expected", [
    ("Five more", ("en", 5)), ("Show me 7 more papers, please", ("en", 7)),
    ("Zeig mir fünf weitere", ("de", 5)), ("Noch mehr!", ("de", None)),
    ("Dame dos más", ("es", 2)), ("Trois autres articles", ("fr", 3)),
    ("Gib mir noch fünf", ("de", 5)), ("Another 12 papers", ("en", 12)),
    ("Tell me more", None), ("five more recent papers", None),
    ("Find more papers on a different topic", None), ("give me 0 more", None),
])
def test_more_only_means_pagination_for_a_standalone_request(text, expected):
    assert more_list_request(text) == expected


@pytest.mark.parametrize("message,topic,n,lang", [
    ("Hey, could u pls show me 3 papres about ABC-123", "ABC-123", 3, "en"),
    ("Ey, zeig mir drei Papre über Rate-X", "Rate-X", 3, "de"),
    ("Montre-moi trois articles sur LAMP2", "LAMP2", 3, "fr"),
    ("¿Dame dos artículos sobre Paper-01?", "Paper-01", 2, "es"),
    ("gimme 2 papers on papres", "papres", 2, "en"),
])
def test_only_the_command_is_corrected(message, topic, n, lang):
    req = paper_list_request(message)
    assert req and (req.topic, req.limit, req.language) == (topic, n, lang)
    assert resolve_chat_task(message) == "sources"


@pytest.mark.parametrize("message,since", [
    ("Show me the six newest papers on microscopy", 0),
    ("Nenn mir die sechs neuesten Paper zu microscopy", 0),
    ("Find six papers on microscopy since 2022", 2022),
    ("Find six papers on microscopy after 2022", 2023),
    ("Gib mir sechs Studien zu microscopy nach 2022", 2023),
])
def test_temporal_lists_keep_the_topic_separate(message, since):
    req = paper_list_request(message)
    assert req and (req.newest, req.since, req.limit, req.topic) == (True, since, 6, "microscopy")


def test_paper_identifier_is_not_the_deliverable():
    doi = "10.1234/test"
    assert resolve_chat_task(f"Which clinical groups were compared in {doi}?") == "answer"
    assert resolve_chat_task(f"Welche Methode wurde im Artikel {doi} verwendet?") == "answer"
    assert resolve_chat_task(f"Find the paper with DOI {doi}") == "sources"
    assert not paper_list_request("Show me six recent papers on microscopy and tell me which method they used")


@pytest.mark.parametrize("text,result", [
    ("Hey, summraize paper #12", ReadingSelection(12, "en")),
    ("Nee, den dritten!", ReadingSelection(3, "de", True)),
    ("No, the 4th one", ReadingSelection(4, "en", True)),
    ("Résume le troisième article", ReadingSelection(3, "fr")),
    ("Resume el segundo artículo", ReadingSelection(2, "es")),
    ("Summarize the second one briefly.", ReadingSelection(2, "en")),
    ("Please summarize the first paper in two sentences.", ReadingSelection(1, "en")),
    ("Fass das dritte Paper kurz zusammen.", ReadingSelection(3, "de")),
    ("Don't summarize the third paper", None),
    ("Summarize paper #2 and compare it with #4", None),
    ("Was the third paper replicated?", None),
])
def test_reference_is_not_a_scientific_question(text, result):
    assert reading_selection(text) == result


@pytest.mark.parametrize("question,count", [
    ("Which methods occur here? Please list three papers.", 3),
    ("Welche Methoden gibt es? Nenne drei Paper.", 3),
    ("Show me 12 papers about sensors", 12),
    ("Find 2024 papers about sensors", None),
    ("Did the study enroll 120 people?", None),
    ("Compare three papers about sensors", None),
    ("List three papers and give two studies on another topic", None),
])
def test_explicit_paper_count_is_not_scientific_quantity(question, count):
    from originrag.retrieval.quick_list import requested_paper_count
    assert requested_paper_count(question) == count


@pytest.mark.parametrize("question", [
    "Not the newest paper", "Show me papers newer than this one", "What did the newest paper conclude?",
    "Show me the newest paper about thermal calibration", "No, do not show the oldest paper",
])
def test_list_recency_does_not_consume_content_or_exclusions(question):
    from originrag.analysis.chat_commands import list_recency
    assert list_recency(question) is None


@pytest.mark.parametrize("text", ["Dame dos artículos sobre sensores y dime quién los financió",
    "Montre-moi trois articles sur la calibration puis explique leurs résultats",
    "Hey, give me ten papers on sensors and tell me who funded them"])
def test_mixed_request_is_not_just_a_list(text):
    assert not paper_list_request(text)
    assert resolve_chat_task(text) == "answer"


def test_typo_in_presence_check_does_not_swallow_content_questions():
    assert presence_language("Hey, can you see my papre?") == "en"
    assert presence_language("¿Puedes ver mi artículo?") == "es"
    assert presence_language("Tu vois mon article ?") == "fr"
    assert presence_language("Can you see my papre's conclusions?") is None


@pytest.mark.parametrize("question,label,expected", [
    ("What publications are available on temperature monitoring?", "paper_list", True),
    ("Which sensors were used in studies to measure temperature?", "paper_list", False),
    ("Which papers about sensors are available, and tell me who funded them?", "paper_list", False),
    ("Which articles address temperature?", "answer", False),
])
def test_model_label_requires_agreement_with_requested_output(question,label,expected):
    assert model_requests_bibliography(dict(status="ready", normalized_question=question, deliverable=label)) == expected


@pytest.mark.parametrize("q,target,lang", [
    ("Hey, could u pls summraize this paper: 10.1234/ABC-X.1", "10.1234/ABC-X.1", "en"),
    ("Résume l’article intitulé « Les papres X-12 »", "Les papres X-12", "fr"),
    ("Resume el artículo titulado «GIVe-19»", "GIVe-19", "es"),
])
def test_named_reading_does_not_correct_the_title(q,target,lang):
    assert summary_request(q) == (target,lang)
def test_numbered_metadata_and_qualified_summary_retain_selected_paper():
    from originrag.analysis.chat_commands import discussion_number
    from originrag.discovery.reading import metadata_request
    assert discussion_number('Who wrote the second one, and what year was it published?') == 2
    assert metadata_request('Who wrote the second one, and what year was it published?')
    assert metadata_request('Who wrote the second one and what year?')
    assert discussion_number('Summarize that second paper, but say if you only have its abstract.') == 2
    assert metadata_request('Give me the DOI of this one.')


def test_pure_bibliography_formatting_does_not_become_search_terms():
    from originrag.retrieval.quick_list import paper_list_request
    result = paper_list_request('Give me three papers in my library about sensor calibration, with titles and years only.')
    assert result and result.limit == 3 and result.topic == 'sensor calibration'
    assert paper_list_request('Give me three papers about sensors and summarize their results, with titles and years only.') is None


@pytest.mark.parametrize('word', ['main', 'last', 'previous', 'primary', 'original', 'current'])
def test_valid_conversational_qualifiers_are_not_misspelling_candidates(word):
    from originrag.analysis.chat_commands import controls
    assert word in controls(f'Show the {word} paper.').split()


@pytest.mark.parametrize('question', ['Now open the paper with DOI 10.1234/example.',
                                      'Please open this paper.', 'Bitte öffne das Paper.'])
def test_opening_a_paper_needs_no_unsolicited_synthesis(question):
    from originrag.analysis.chat_commands import locate_paper_request
    assert locate_paper_request(question)


def test_multi_field_metadata_does_not_swallow_an_additional_factual_question():
    from originrag.discovery.reading import metadata_request
    assert metadata_request('Please give me the original title, journal, authors and year.')
    assert metadata_request('Give me its title and DOI again.')
    assert not metadata_request('Give me its title and DOI and describe their results.')
    assert not metadata_request('Give me the title and DOI, then one cautious sentence for a review.')
