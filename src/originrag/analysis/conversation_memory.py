"""Extractive, request-scoped memory. Saved conversations remain unchanged."""

import json
import re

from originrag.analysis.context_budget import estimate_prompt_tokens as cost


def terms(text):
    return set(re.findall(r"\w{4,}", text.casefold()))


_QUESTION_WORDS = frozenset("""about above after again also answer authors before below between could directly
discuss discussion difference differences explain findings found give have into main many mean measured measurement method methods more
most only paper please question report research result results said sample show significant study studies summary
than that their them then there these they this those total used using were what when where which while will with would
aber alle also antwort artikel aufgabe bitte dabei damit dann dass daten diese diesen dieser dieses direkt ergebnis
ergebnisse etwas frage fragen gefunden gibt haben hatten hier kann kannst keine können koennen methode methoden
mehr mich nicht noch oder paper bitte sagt sagen sein sich sind soll studie studien über ueber und unser unsere
unserer unterschied viele waren welche welchen welcher welches werden wurde wurden zeigen zusammen""".split())


def follows_paper_topic(question, previous_question, previous_answer):
    """Recognize an elliptical follow-up by shared content, without rewriting any term."""
    def content(text):
        return {word for word in terms(text) if word not in _QUESTION_WORDS and not word.isdigit()}
    current = content(question)
    if not current:
        return False
    known = content(previous_question + " " + previous_answer)
    shared = current & known
    return bool(shared and (len(shared) >= 2 or any(len(word) >= 6 for word in shared)))


def relevant_excerpt(text, keywords, limit):
    if len(text) <= limit:
        return text
    # Retain complete sentences where possible, in their original order.
    pieces = re.split(r"(?<=[.!?])\s+|\n+", text)
    candidates = []
    for i, piece in enumerate(pieces):
        for start in range(0, len(piece), 400):
            part = piece[start:start + 400]
            candidates.append((len(terms(part) & keywords), i, start, part))
    selected, remaining = [], max(0, limit - 6)
    for score, i, start, part in sorted(candidates, key=lambda x: (-x[0], x[1], x[2])):
        if len(part) <= remaining:
            selected.append((i, start, part))
            remaining -= len(part) + 5
    if not selected:
        return text[:max(0, limit - 2)] + " …"
    return " … ".join(p for _, _, p in sorted(selected)) + " …"


def compact_history(history, question, token_budget):
    """Keep recent turns, the initial intent and relevant earlier wording, never inferred facts."""
    keywords = terms(question)
    if history:
        keywords |= terms(history[-1][0])
    def rank(i):
        q, a = history[i]
        return (3 if i >= len(history) - 2 else 2 if i == 0 else 1,
                len(terms(q + " " + a) & keywords), i)
    selected = []
    for i in sorted(range(len(history)), key=rank, reverse=True):
        q, a = history[i]
        pair = [q, a]
        trial = sorted(selected + [(i, pair)])
        if cost(json.dumps([p for _, p in trial], ensure_ascii=False)) > token_budget:
            pair = [relevant_excerpt(q, keywords, 360), relevant_excerpt(a, keywords, 700)]
        trial = sorted(selected + [(i, pair)])
        if cost(json.dumps([p for _, p in trial], ensure_ascii=False)) <= token_budget:
            selected = trial
    memory = [pair for _, pair in selected]
    shortened = len(selected) != len(history) or any(pair != list(history[i]) for i, pair in selected)
    return memory, shortened


def history_turns(turns, paper_id, question, limit=32):
    """Choose a bounded number of result files to load, all from this paper and this chat."""
    matching = [t for t in turns if t.get("task") == "paper_discussion" and t.get("paper_id") == paper_id]
    keywords = terms(question)
    order = sorted(range(len(matching)), key=lambda i: (
        3 if i >= len(matching)-2 else 2 if i == 0 else 1,
        len(terms(matching[i].get("user", "")) & keywords), i), reverse=True)[:limit]
    return [matching[i] for i in sorted(order)], len(matching)


def paper_identity_context(turns, catalogue, limit=8):
    """Keep cross-paper references intelligible without importing earlier model claims."""
    titles = {p.get('paper_id'): str(p.get('title') or '')[:300] for p in catalogue}
    identities = {}
    visit = 0
    last_pid = None
    for turn in turns:
        pid = turn.get('paper_id')
        if turn.get('task') != 'paper_discussion' or not pid:
            continue
        if pid != last_pid:
            visit += 1
            last_pid = pid
        identities.setdefault(pid, dict(order_first_discussed=len(identities) + 1, paper_id=pid,
                               title=titles.get(pid, ''), reader_request=str(turn.get('user') or '')[:240]))
        identities[pid]['last_discussed_visit'] = visit
    values = [p for p in identities.values() if p['title']]
    if len(values) <= limit:
        return values
    opening = min(2, max(0, limit))
    return values[:opening] + (values[-(limit-opening):] if limit > opening else [])


def _return_command(question):
    match = re.search(
        r"\b(?:back to (?:the |that |our )?|zur[uü]ck (?:zu dem|zum) )"
        r"([^.,:;!?]{0,100}?)\b(?:paper|article|study|artikel|studie)\b", question, re.I)
    prefix = re.split(r'[.:;!?]', question[:match.start()])[-1] if match else ''
    if match and re.search(r"\b(?:not|never|don't|dont|nicht|keinesfalls)\b", prefix, re.I):
        return None
    return match


def returning_to_paper(question):
    return _return_command(question) is not None


def returning_to_list(question):
    command = _return_command(question)
    return bool(command and re.match(
        r'\s+(?:(?:from|in|on) (?:that|this|the|your) list|(?:aus|in) (?:der|dieser|deiner) liste)\b',
        question[command.end():], re.I))


def returning_paper_id(question, turns, catalogue=(), *, list_choices=()):
    """Resolve a return within this conversation, not another chat or the catalogue."""
    command = _return_command(question)
    if command is None:
        return None
    reference = command[1].strip().casefold()
    visits = []
    for turn in turns:
        paper = turn.get("paper_id") if turn.get("task") == "paper_discussion" else None
        if paper and (not visits or visits[-1] != paper):
            visits.append(paper)
    if returning_to_list(question):
        visits = [p['paper_id'] for p in list_choices if p.get('paper_id')]
    if not visits:
        return None
    tail = re.split(r'[.:;!?]', question[command.end():], maxsplit=1)[0]
    clause = reference + ' ' + tail
    task_tail = re.search(r'^\s+(?:and|und)\s+(?:please\s+|bitte\s+)?'
                          r'(?:summari[sz]e|read|explain|describe|lies|erkläre)\s+'
                          r'(?:it|its|that|this|es|dessen|das)\b', tail, re.I)
    if re.search(r'\b(?:or|oder)\b', clause, re.I) or (
            re.search(r'\b(?:and|und)\b', clause, re.I) and not task_tail):
        return None
    from originrag.retrieval.paper_lookup import catalogue_words
    titles = {p.get('paper_id'): p.get('title', '') for p in catalogue}
    first_questions = {}
    for turn in turns:
        if turn.get('task') == 'paper_discussion' and turn.get('paper_id') in visits:
            first_questions.setdefault(turn['paper_id'], turn.get('user', ''))
    def matches_clues(key, label):
        return set(catalogue_words(label).split()) <= set(catalogue_words(
            titles.get(key, '') + ' ' + first_questions.get(key, '')).split())
    from originrag.analysis.chat_commands import discussion_number
    unique = list(dict.fromkeys(visits))
    def resolve(label):
        order, _, clue = label.partition(' ')
        number = discussion_number('What about the ' + order + ' paper?')
        if order in {'original', 'ursprünglichen', 'ursprunglichen'}:
            candidate = visits[0]
        elif order in {'previous', 'vorherigen'}:
            candidate = visits[-2] if len(visits) > 1 else None
        elif number:
            candidate = unique[number - 1] if number <= len(unique) else None
        elif not label:
            return visits[-1]
        else:
            candidates = [key for key in unique if matches_clues(key, label)]
            return candidates[0] if len(candidates) == 1 else None
        return candidate if candidate and matches_clues(candidate, clue) else None
    candidate = resolve(reference)
    exclusion = re.search(r'\b(?:not|nicht)\s+(?:(?:the|das|dem) )?(.+)', tail, re.I)
    if exclusion and candidate:
        label = re.sub(r'\s+(?:paper|article|study|artikel|studie)$', '', exclusion[1].strip(), flags=re.I).casefold()
        if resolve(label) == candidate or (label and matches_clues(candidate, label)):
            return None
    return candidate
