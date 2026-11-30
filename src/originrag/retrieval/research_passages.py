"""Short, attributable extracts from the actual retrieval window, not generated claims."""

import re
import unicodedata
from itertools import zip_longest

from originrag.analysis.evidence_pack_grading import question_relevance_terms
from originrag.retrieval.chunk_quality import REFERENCE_HEADING, reference_like_passage
from originrag.retrieval.keyword import normalize_text
from originrag.retrieval.report_scope import report_question_body


_PUBLISHING_TEXT = re.compile(
    r'\b(?:peer review information|publisher[’\']?s note|reprints and permissions|'
    r'competing interests|author contributions|acknowledg[e]?ments|'
    r'creative commons attribution|correspondence and requests for materials)\b', re.I)


def passage_query_terms(question):
    terms = set(question_relevance_terms(question, include_short_identifiers=True))
    terms -= set('new newest latest recent recently published publication journal journals paper papers '
                 'neue neuen neueste neuste aktuell aktuelle zeig zeigen geben bitte'.split())
    # A venue clause locates a report; it is not scientific support inside an excerpt.
    from originrag.retrieval.paper_lookup import citation_lookup
    lookup = citation_lookup(question)
    if lookup:
        terms -= set(normalize_text(lookup.venue).split())
    return terms


def report_queries(question, doi=None):
    """Search what was asked *inside* a resolved report, not its repeated DOI footer."""
    if doi:
        question = report_question_body(question, doi) or question
        question = re.sub(r"(?:https?://(?:dx\.)?doi\.org/|\bDOI\s*:?\s*)?" + re.escape(doi),
                          " ", question, flags=re.I)
        question = re.sub(r"\b(?:describe|use|discuss|review|consider|explain|analy[sz]e) "
                          r"(?:(?:this|that|the|one) (?:single )?(?:paper|report|study|article) only|"
                          r"(?:only|exclusively|solely) (?:this|that|the|one) (?:single )?(?:paper|report|study|article))\b",
                          " ", question, flags=re.I)
        question = re.sub(r"\b(?:beschreibe|analysiere|verwende|nutze|erläutere|bitte)\s+"
                          r"(?:nur|ausschlie(?:ß|ss)lich)\s+(?:dieses|diesen|diese|das|den|die)\s+"
                          r"(?:(?:einzelne\w*|eine\w*)\s+)?(?:paper|bericht|artikel|studie)\b",
                          " ", question, flags=re.I)
    parts = re.split(r"\?\s+|\b(?:and|und)\s+(?=(?:how|which|what|who|where|when|"
                     r"wie|welche\w*|wer|wo\w*|wann)\b)", question, maxsplit=2, flags=re.I)
    return [p.strip(" \t.,:;?!") for p in parts if re.search(r"\w", p)]


def report_needs_translation(clauses):
    """Use the multilingual planner selectively; don't tax ordinary English report lookups."""
    return any(re.search(r"\b(?:welche\w*|wurde\w*|worauf|woher|zwischen|wie|worin|was ist|"
                         r"quel(?:le)?s?|comment|pourquoi|dans cette|cómo|cuáles|qué|según)\b"
                         r"|[\u3040-\u30ff\u3400-\u9fff\u0400-\u04ff]", clause, re.I)
               for clause in clauses)


def interleave_passages(rankings, limit):
    """Give each explicitly asked subquestion a turn within the existing passage budget."""
    result, seen = [], set()
    leading_clauses = {}
    for ranked in rankings:
        for row in ranked[:2]:
            if row.get("report_search_clause"):
                leading_clauses.setdefault(row["chunk_id"], []).append(row["report_search_clause"])
    for layer in zip_longest(*rankings):
        for row in layer:
            if row and row["chunk_id"] not in seen:
                seen.add(row["chunk_id"])
                clauses = leading_clauses.get(row["chunk_id"], [])
                result.append({**row, "report_window_alternatives": clauses} if len(clauses) > 1 else row)
                if len(result) >= limit:
                    return result
    return result


def report_author(question):
    """Recognise a direct question about a single named report, not a literature comparison."""
    if re.search(r"\b(?:other|elsewhere|replicat\w*|across|compare|contrast|papers|studies|andere\w*|vergleich\w*|studien)\b", question, re.I):
        return None
    if not re.match(r"(?:did|does|was|were|which|what|how|hat|haben|wurde[n]?|welche\w*|wie)\b", question.strip(), re.I):
        return None
    names = re.findall(r"\b(?:paper|article|report|study|artikel|studie)\s+(?:by|von)\s+([^\W\d_]+(?:[-’'][^\W\d_]+)*)\s+et\s+al\b", question, re.I)
    years = re.findall(r"\b(?:19|20)\d{2}\b", question)
    if len(names) == 1 and len(years) <= 1 and len(re.findall(r"\bet\s+al\b", question, re.I)) == 1:
        return names[0], years[0] if years else ""
    return None


def reading_passages(question, chunks, limit=3, *, count_conflicts=()):
    def identifier_text(text):
        return re.sub('[‐‑–−]', '-', unicodedata.normalize('NFKC', text))
    query = re.sub(r"(?:https?://(?:dx\.)?doi\.org/|\bdoi:?\s*)?10\.\d{4,9}/\S+", "", question, flags=re.I)
    terms = passage_query_terms(query)
    identifiers = re.findall(r'\b(?=[\w-]*\d)[A-Za-z][\w-]*\b', identifier_text(query))
    methods = bool(re.search(r"\b(?:methods?|measured|groups|participants|methode\w*|gemessen|gruppen)\b", query, re.I))
    candidates = []
    for chunk in chunks:
        if not chunk.get("paper_id") or not chunk.get("evidence_id"):
            continue
        if chunk.get("section") in {"references", "bibliography", "table"} or set(chunk.get("quality_flags") or ()) & {"reference_like", "table_like"}:
            continue
        body = REFERENCE_HEADING.split(chunk.get("text") or "", maxsplit=1)[0]
        if reference_like_passage(body):
            continue
        text = " ".join(body.split())
        if str(chunk.get("page_range") or "").split("-")[0] == "1" or re.match(r"(?:research article|original article|open access)\b", text, re.I):
            heading = re.search(r"\bAbstract\b\s*[:.]?\s+(?=[A-Z])", text)
            if heading:
                text = text[heading.end():]
        for sentence in re.split(r"(?<=[.!?])\s+(?=[A-Z0-9“])", text):
            if not 35 <= len(sentence) <= 580 or not sentence.endswith((".", "!", "?")):
                continue
            if any(mark in sentence for mark in ("[[", "[...]", "…")) or re.search(r"10\.\d{4,9}/|doi\.org/", sentence, re.I):
                continue
            if re.match(r"(?:research article|original article|copyright|open access|received:|editor:)\b", sentence, re.I):
                continue
            if _PUBLISHING_TEXT.search(sentence) or reference_like_passage(sentence):
                continue
            matched = terms.intersection(normalize_text(sentence).split())
            normalized = sentence.casefold().replace("‑", "-").replace("‐", "-")
            direct = any(chunk["evidence_id"] in c["evidence_ids"]
                         and re.search(r"\b" + re.escape(c["source"]) + r"\b", normalized)
                         for c in count_conflicts)
            if identifiers and not direct and not any(re.search(
                r'(?<!\w)' + re.escape(term) + r'(?!\w)', identifier_text(sentence), re.I) for term in identifiers):
                continue
            if matched or direct:
                section_bonus = int(methods and chunk.get("section") in {"abstract", "methods"})
                candidates.append(((direct, len(matched) + section_bonus), chunk, sentence))
    candidates.sort(key=lambda x: x[0], reverse=True)  # retain retrieval order for equal matches
    hits, seen, chunks_seen = [], set(), set()
    for _, chunk, sentence in candidates:
        if sentence in seen or chunk["evidence_id"] in chunks_seen:
            continue
        hits.append((chunk, sentence))
        seen.add(sentence)
        chunks_seen.add(chunk["evidence_id"])
        if len(hits) == limit:
            break
    return hits


def reading_result(hits):
    if not hits:
        return "I couldn’t locate a directly matching passage in this search. Try a paper title, DOI or a more specific term."
    lines = ["I couldn’t verify a summary. These are passages from the papers, not a conclusion:"]
    for chunk, quote in hits:
        page = chunk.get("page_range")
        location = f", p. {page}" if page and page != "?" else ""
        lines.append(f"“{quote}” — {chunk.get('title') or chunk['paper_id']}{location} ({chunk['evidence_id']})")
    return "\n\n".join(lines)
