import json

import pytest

from originrag.retrieval.keyword import normalize_text, count_normalized_occurrences, _make_snippet, _source_offset
from originrag.retrieval.fts_index import build_fts_index, search_chunks_bm25, build_fts_query
from originrag.reply_language import reply_language, conversation_language_instruction
from originrag.analysis.prompts import build_citation_answer_prompt
from originrag.retrieval.chunk_quality import classify_chunk_quality


@pytest.mark.parametrize('text,expected', [
    ('α β Γ Δ κ λ Ω', 'alpha beta gamma delta kappa lambda omega'),
    ('TNF-β and IL-1β', 'tnf beta and il 1beta'),
    ('ϐ ϑ µ μ', 'beta theta mu mu'),
    ('پژوهش دربارهٔ سلول‌های کبدی', 'پژوهش درباره سلول های کبدی'),
    ('كبدی كبدي کبدی', 'کبدی کبدی کبدی'),
    ('۱۲۳ ١٢٣ 123', '123 123 123'),
    ('Straße ı 測定', 'straße ı 測定'),
])
def test_search_keeps_unicode_and_matches_scientific_spellings(text, expected):
    assert normalize_text(text) == expected
    assert normalize_text(expected) == expected


def test_persian_word_boundaries_do_not_match_inside_longer_words():
    assert count_normalized_occurrences(normalize_text('ژن ژنوم ژن'), 'ژن') == 2
    assert count_normalized_occurrences(normalize_text('β-catenin delta'), 'alpha') == 0


def test_persian_passage_is_not_classified_as_empty_or_short():
    text = 'در این پژوهش نقش بیان ژن در سلول‌های کبدی بررسی شد. ' * 15
    quality = classify_chunk_quality(text)
    assert quality['word_count'] >= 150
    assert not quality['is_low_text_quality']


def test_unicode_snippet_offsets_point_to_original_pdf_words():
    original = 'Background unrelated. ' * 40 + 'پژوهش دربارهٔ کبدی: IL-1β و Δ'
    normalized = normalize_text(original)
    assert original[_source_offset(original, normalized.index('پژوهش'))] == 'پ'
    assert original[_source_offset(original, normalized.index('delta'))] == 'Δ'
    assert 'پژوهش' in _make_snippet('پژوهش', ['پژوهش'], original, window=80)


@pytest.mark.parametrize('query,documents', [
    ('β', ['The β response was measured in this study.', 'The beta response was measured in this study.']),
    ('delta', ['The Δ response was measured in this study.', 'The delta response was measured in this study.']),
    ('IL-1β', ['IL-1β expression was measured in this study.', 'IL-1beta expression was measured in this study.']),
    ('کبدی', ['پژوهش درباره سلول کبدی.', 'پژوهش درباره سلول كبدي.']),
    ('۲۰۲۵', ['پژوهش در سال ۲۰۲۵ انجام شد.', 'پژوهش در سال 2025 انجام شد.']),
])
def test_unicode_retrieval_uses_existing_raw_fts_rows(tmp_path, query, documents):
    chunks = tmp_path / 'chunks'
    chunks.mkdir()
    papers = tmp_path / 'papers.tsv'
    papers.write_text('paper_id\ttitle\tfulltext_status\nP1\tStudy one\tchunked\nP2\tStudy two\tchunked\n', encoding='utf-8')
    rows = [{'paper_id': f'P{i}', 'chunk_id': f'C{i}', 'section': 'results', 'text': (text + ' ') * 40}
            for i, text in enumerate(documents, 1)]
    (chunks / 'papers.jsonl').write_text('\n'.join(json.dumps(r, ensure_ascii=False) for r in rows) + '\n', encoding='utf-8')
    index = tmp_path / 'index.sqlite'
    build_fts_index(chunks, papers, index)
    results = search_chunks_bm25(query, chunks, papers, index_path=index)
    assert {r['paper_id'] for r in results} == {'P1', 'P2'}
    assert '"' in build_fts_query(query)


@pytest.mark.parametrize('question,language', [
    ('لطفاً درباره نقش TNF-β در مالاریا توضیح بده.', 'fa'),
    ('این مقاله را خلاصه کن.', 'fa'),
    ('Summarize this paper in Farsi.', 'fa'),
    ('Please reply in Persian.', 'fa'),
    ('لطفاً این مقاله را به انگلیسی خلاصه کن.', 'en'),
    ('لطفاً این مقاله را به آلمانی خلاصه کن.', 'de'),
    ('Explain β and Δ in English.', 'en'),
    ('Was bedeutet β?', 'en'),
    ('Was bedeutet β? Auf Deutsch bitte.', 'de'),
])
def test_persian_replies_without_changing_existing_default_policy(question, language):
    assert reply_language(question) == language


def test_persian_language_instruction_is_shared_by_scientific_and_chat_prompts():
    question = 'لطفاً نقش TNF-β را توضیح بده.'
    rule = conversation_language_instruction(question)
    assert 'Persian (Farsi' in rule and 'unchanged' in rule
    prompt = build_citation_answer_prompt(question, {'chunks': []})
    assert rule in prompt
    assert 'in English by default' not in prompt
