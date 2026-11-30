import json

import pytest

from originrag.analysis.reading_support import interpretation_passages
from originrag.analysis.context_budget import estimate_prompt_tokens
from originrag.paper_discussion import bibliography, discussion_prompt, reference_request, refers_to_paper


def test_scientific_sentences_keep_citations_and_parenthetical_conditions():
    from originrag.analysis.reading_support import source_sentences
    text = ('Smith et al. Reported a failed knockout (Fig. S2). '
            'A conditional mutant grew (Fig. 3 and Supplementary text), but only with the inducer. '
            'The authors did not infer essentiality.')
    assert list(source_sentences(text)) == [
        'Smith et al. Reported a failed knockout (Fig. S2).',
        'A conditional mutant grew (Fig. 3 and Supplementary text), but only with the inducer.',
        'The authors did not infer essentiality.',
    ]


@pytest.mark.parametrize("q", [
    "Show me the source for that statement.",
    "Which references support this claim?",
    "Zeig mir bitte die Belege für diese Aussage.",
])
def test_claim_support_is_not_the_bibliography(q):
    assert refers_to_paper(q)
    assert not reference_request(q)


def test_main_comparisons_followup_retains_selected_paper():
    assert refers_to_paper('What are the main comparisons and how do the cohorts relate to each other?')
    assert not refers_to_paper('What are the main comparisons in the new unrelated paper by Jones?')


@pytest.mark.parametrize('question', [
    'Now summarize the experimental evidence in three sentences without mixing up those systems.',
    'What should I not claim based on these experiments? Two bullets please.',
    'Then describe the methods briefly.',
])
def test_deictic_method_followups_keep_the_current_article(question):
    assert refers_to_paper(question)


@pytest.mark.parametrize("q", ["Show all references.", "List all sources.", "Zeig mir das Literaturverzeichnis."])
def test_explicit_bibliography_still_works(q):
    assert reference_request(q)


def sample_passages():
    return [
        {"page": 2, "text": "We did not directly measure temperature; we inferred it from resistance."},
        {"page": 3, "text": "One explanation for the temperature drift is a change in resistance."},
        {"page": 4, "text": "No significant rainfall difference was detected between the two seasons."},
    ]


def test_qualifiers_are_verbatim_relevant_and_page_backed():
    original = sample_passages()
    chosen = interpretation_passages(original, "Was temperature directly measured or inferred?")
    assert {x["page"] for x in chosen} == {2, 3}
    for x in chosen:
        assert x["text"] in next(p["text"] for p in original if p["page"] == x["page"])
    assert interpretation_passages(original, "How many authors contributed?") == []
    assert interpretation_passages(original, "Was wind speed directly measured?") == []


@pytest.mark.parametrize("window", [2048, 4096])
def test_qualifiers_do_not_blow_context_budget_or_come_from_old_answers(window):
    info = {}
    history = [("Was temperature directly measured?", "Hallucinated claim: definitely measured!")]
    prompt, _ = discussion_prompt("Does that prove there was drift?", "Sensors", [], history,
                                  window, 400, pages=sample_passages(), context_info=info)
    payload = json.loads(prompt.split("\n", 1)[1])
    anchors = payload["measurement_and_inference_passages"]
    assert "Hallucinated" not in json.dumps(anchors)
    assert anchors == info["interpretation_passages"]
    assert estimate_prompt_tokens(prompt) + 400 + 128 <= window
    assert info["prompt_tokens_estimated"] == estimate_prompt_tokens(prompt)


def test_no_fabricated_page_numbers():
    assert not interpretation_passages([{"text": "We did not directly measure temperature in the sample."}],
                                       "Did they directly measure temperature?")


def test_summary_retains_explicit_unmeasured_quantities_without_question_keyword_overlap():
    selected = interpretation_passages(sample_passages(), 'Summarize this paper in three sentences.')
    assert selected == sample_passages()[:1]
    prompt, _ = discussion_prompt('Summarize this paper.', 'Sensors', [], [], 4096, 500,
                                  pages=sample_passages())
    payload = json.loads(prompt.split('\n', 1)[1])
    assert payload['measurement_and_inference_passages'] == selected


def test_clinical_exclusion_conditions_are_not_conditional_mutants():
    from originrag.analysis.reading_support import experimental_context_passages
    assert not experimental_context_passages([{'page': 2, 'text':
        'Children with another condition were excluded if they were unable to participate.'}],
        'Summarize this paper.')


def test_brief_overview_is_bounded_and_preserves_source_limitations():
    from originrag.analysis.reading_support import brief_overview_passages
    pages=[{'page':i,'text':('We studied optical sensors in a field experiment. '*20)} for i in range(1,6)]
    pages[-1]['text']='We did not directly measure temperature; we inferred it from resistance.'
    original=json.dumps(pages)
    selected=brief_overview_passages(pages,'Summarize this paper in three short sentences.')
    assert selected == pages[:2] + pages[-1:]
    info={}
    prompt,_=discussion_prompt('Summarize this paper briefly.','Sensors',[],[],8192,800,pages=pages,context_info=info)
    assert info['source_scope']=='overview'
    assert json.loads(prompt.split('\n',1)[1])['excerpts']==selected
    assert info['source_pages']==[1,2,5]
    assert json.dumps(pages)==original
    assert estimate_prompt_tokens(prompt)+800+128 <=8192


def test_brief_overview_includes_authors_discussion_without_fabricating_a_summary():
    from originrag.analysis.reading_support import brief_overview_passages
    pages=[{'page':i,'text':'An experimental report on optical sensors. '*20} for i in range(1,6)]
    summary='We studied sensors in two cities. Both sites had improved calibration. Further work is needed.'
    pages[3]['text']='Discussion\n'+summary+'\nMore text. '*60
    assert {'page':4,'text':summary} in brief_overview_passages(pages,'Briefly summarize this paper.')


@pytest.mark.parametrize('question', [
    'Summarize the methods briefly.', 'Summarize this paper and explain its limitations.',
    'Please summarize figure 3.', 'Summarize what they measured in three sentences.',
    'Summarize this paper in detail.', 'Brief summary specifically about coastal sites.',
    'Summarize the paper, focusing on wind speed.',
])
def test_focused_or_detailed_reading_does_not_take_overview_shortcut(question):
    from originrag.analysis.reading_support import brief_overview_passages
    pages=[{'page':i,'text':'Some article text. '*100} for i in range(1,8)]
    assert not brief_overview_passages(pages,question)


def test_causal_question_does_not_highlight_unrelated_nonsignificant_findings():
    unrelated = {"page": 2, "text": "No significant association was found between a different measure and the outcome."}
    relevant = {"page": 3, "text": "The observational design does not establish a causal effect of tree cover on temperature."}
    assert interpretation_passages([unrelated, relevant],
        "Does the observational association prove causality?") == [relevant]


def test_experimental_systems_keep_failed_and_conditional_results_separate():
    from originrag.analysis.reading_support import experimental_context_passages
    passages = [
        {'page': 2, 'text': 'In the loss-of-function clone, activating regulator X failed to restore differentiation.'},
        {'page': 3, 'text': 'Deleting the repressor in a conditional mutant increased differentiation in the permissive condition.'},
    ]
    assert experimental_context_passages(passages, 'What did they modify, and what happened?') == passages
    assert not experimental_context_passages(passages, 'Who funded the study?')
    prompt, _ = discussion_prompt('Summarize in three sentences.', 'A study', [], [], 4096, 400, pages=passages)
    payload = json.loads(prompt.split('\n', 1)[1])
    assert payload['experimental_context_passages'] == passages
    assert 'Do not merge them' in payload['experimental_context_instruction']
    assert estimate_prompt_tokens(prompt) + 400 + 128 <= 4096


def test_experimental_question_is_not_extracted_as_a_finding():
    from originrag.analysis.reading_support import experimental_context_passages
    question = 'We investigated whether the mutant cells were unable to divide as observed in the knockout.'
    outcome = 'Unexpectedly, division was enhanced in the promoter mutant.'
    explanation = 'The two interventions therefore had opposite effects.'
    pages = [{'page': 4, 'text': ' '.join([question, outcome, explanation])},
             {'page': 5, 'text': 'REFERENCES\n1. Smith (2024). Conditional mutants failed to grow.'},
             {'page': 6, 'text': '2. Jones (2020). A conditional deletion prevented development.'}]
    selected = experimental_context_passages(pages, 'What did the experiments show?')
    assert selected == pages[:1]
    assert not experimental_context_passages([{'page': 4, 'text': question}], 'Summarize the experiment.')


@pytest.mark.parametrize("content", ["{broken", "[]", '{"paper_id":"OTHER","pages":[]}',
                                      '{"paper_id":"A","pages":[null,{"text":42}]}'])
def test_broken_extraction_uses_registered_pdf_fallback(tmp_path, content):
    path = tmp_path / "A.json"
    path.write_text(content)
    answer = bibliography(path, "A", lambda: [{"page": 3, "text": "References\n1. Sample paper. 2020."}])
    assert "Sample paper" in answer
def test_editorial_assessment_is_separate_from_authors_summary():
    from originrag.analysis.reading_support import brief_overview_passages, editorial_passages
    text = ('Title\nEditorial assessment\nThe study disproves a direct role for marker X.\n'
            'Abstract\nWe measured marker X and found no association in the sampled cells.\n' +
            'Authors report no perturbation experiment. ' * 40)
    pages = [{'page': 1, 'text': text}, *[{'page': p, 'text': 'Additional methods.'} for p in range(2, 6)]]
    assert editorial_passages(pages)[0]['text'] == 'The study disproves a direct role for marker X.'
    overview = brief_overview_passages(pages, 'Summarize it in two sentences.')
    assert 'disproves' not in overview[0]['text']
    assert 'no perturbation' in overview[0]['text']
    assert pages[0]['text'] == text
    prompt, _ = discussion_prompt('What did they actually measure?', 'Markers', [], [], 8192, 400, pages=pages)
    assert 'separately headed editorial assessment' in prompt


def test_necessity_question_highlights_dependencies_without_inventing_sufficiency():
    pages = [{'page': 3, 'text': 'In the conditional cell line, growth was completely dependent on ligand addition.'}]
    selected = interpretation_passages(pages, 'Does this demonstrate necessity or sufficiency?')
    assert selected == pages
    prompt, _ = discussion_prompt('Does this demonstrate necessity or sufficiency?', 'Control study', [], [], 4096, 400, pages=pages)
    assert 'does not by itself establish that the factor alone is sufficient' in prompt


def test_statistical_comparisons_preserve_outcomes_qualifiers_and_values():
    from originrag.analysis.reading_support import statistical_context_passages
    pages = [{'page': 4, 'text': 'The sensor voltage showed a trend between sites (P = 0.08). '
              'The voltage-to-current ratio differed significantly between sites (P = 0.03).'},
             {'page': 5, 'text': 'Unrelated rainfall differed between seasons (P = 0.02).'}]
    q = 'What did the sensor comparison show about voltage?'
    selected = statistical_context_passages(pages, q)
    assert len(selected) == 2 and all(p['page'] == 4 for p in selected)
    assert 'trend' in selected[0]['text'] and '0.08' in selected[0]['text']
    assert not statistical_context_passages(pages, 'Who wrote the paper?')
    info = {}
    prompt, _ = discussion_prompt(q, 'Sensor study', [], [], 4096, 400, pages=pages, context_info=info)
    assert info['statistical_comparison_passages'] == selected
    assert 'do not call it statistically significant' in prompt
    assert estimate_prompt_tokens(prompt) + 528 <= 4096


def test_cohort_anchors_keep_the_actual_comparison_not_only_total_enrollment():
    from originrag.paper_discussion import _design_lines
    total = 'We recruited 60 patients and 70 controls for sequencing (Fig. S1).'
    comparison = ('We performed unmatched comparisons between 45 cases and 51 controls '
                  'and matched comparisons between 20 cases and 20 controls.')
    secondary = ('No difference was found in secondary cases compared to controls '
                 '(n = 28 cases, n = 40 controls; P = 0.4; see Supplementary Fig. 3A).')
    pages = [{'page': 1, 'text': total}, {'page': 2, 'text': comparison + ' ' + secondary}]
    question = 'Explain the cohorts and sample sizes.'
    anchors = _design_lines(pages, question)
    assert anchors[0] == {'page': 2, 'text': comparison}
    assert {'page': 2, 'text': secondary} in anchors
    prompt, _ = discussion_prompt(question, 'Study', [], [], 4096, 500, pages=pages)
    assert 'total sequenced controls separate' in prompt
    assert 'report the discrepancy' in prompt
    assert estimate_prompt_tokens(prompt) + 628 <= 4096
