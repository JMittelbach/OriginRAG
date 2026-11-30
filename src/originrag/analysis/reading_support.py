"""Source-backed reminders for questions about measurements and conclusions."""

import re
import unicodedata


_CHECK = re.compile(
    r"\b(?:prov(?:e|es|en)|proof|necessity|sufficiency|necessary|sufficient|direct(?:ly)?|measur\w*|infer\w*|conclud\w*|"
    r"beweis\w*|beleg\w*|direkt\w*|gemessen|mess\w*|schlussfolg\w*|"
    r"heisst|bedeutet|zeigt das|does (?:that|this) mean)\b", re.I)
_CUES = (
    (5, re.compile(r"\b(?:did not|do not|could not|not possible to|unable to)\b.{0,70}"
                   r"\b(?:measur\w*|establish|determine|conclud\w*|distinguish|infer\w*)\b", re.I)),
    (4, re.compile(r"\b(?:hypothes\w*|one (?:possible )?explanation|may reflect|might reflect)\b", re.I)),
    (3, re.compile(r"\b(?:not (?:statistically )?significant|did not differ significantly|"
                   r"no significant|does not (?:prove|establish|imply)|cannot (?:exclude|rule out))\b", re.I)),
    (1, re.compile(r"\b(?:limitation\w*|inferred|inference|consistent with)\b", re.I)),
    (2, re.compile(r'\b(?:essential|necessary|sufficient|dependent on)\b', re.I)),
)
_STOP = set("what which were this that they their does could would mean please paper study"
            " explain briefly measured directly measure about findings nicht bitte haben wurden"
            " diese dieser dieses paper zeigt means prove evidence".split())
_CAUSAL = re.compile(r"\b(?:causal\w*|causat\w*|kausal\w*|urs[aä]ch\w*)\b", re.I)
_CAUSAL_DESIGN = re.compile(r"\b(?:causal\w*|causat\w*|kausal\w*|urs[aä]ch\w*|"
                            r"random\w*|confound\w*|observational|beobachtungs\w*)\b", re.I)

_EDITORIAL = re.compile(
    r"(?:^|\n)[ \t]*(?:eLife Assessment|Editor(?:s|['’]s|s['’])? (?:assessment|summary)|"
    r"Editorial (?:assessment|summary)|Peer review assessment)[ \t]*\n"
    r"(?P<text>.{20,4000}?)(?=\n[ \t]*(?:Abstract|Introduction)\b)", re.I | re.S)


def editorial_passages(passages):
    """Identify explicitly headed editorial material, not the authors' findings."""
    return [{'page': part.get('page'), 'text': ' '.join(match['text'].split())}
            for part in passages[:3] for match in _EDITORIAL.finditer(part.get('text', ''))][:3]


def _words(text):
    return set(re.findall(r"\w{4,}", unicodedata.normalize("NFKC", text).casefold())) - _STOP


def source_sentences(text):
    """Keep figure references and parenthetical qualifications inside their sentence."""
    text = ' '.join(str(text or '').split())
    start = 0
    for boundary in re.finditer(r'(?<=[.!?])\s+(?=[A-ZÀ-ÖØ-Þ])', text):
        sentence = text[start:boundary.start()]
        if re.search(r'\b(?:Figs?|Drs?|Prof|al|vs|e\.g|i\.e)\.$', sentence, re.I):
            continue
        if sentence.count('(') > sentence.count(')') or sentence.count('[') > sentence.count(']'):
            continue
        yield sentence
        start = boundary.end()
    if start < len(text):
        yield text[start:]


def interpretation_passages(passages, question, previous_question=""):
    """Copy measured-vs-inferred qualifiers; never invent a conclusion or substitute prior replies."""
    overview = bool(re.search(r'\b(?:summ\w*|main findings?|primary findings?|zusammenfass\w*|hauptergebnis\w*)\b', question, re.I))
    if not overview and not _CHECK.search(unicodedata.normalize("NFKC", question)):
        return []
    keywords = _words(question) | _words(previous_question)
    if re.search(r'\b(?:necessity|sufficiency|necessary|sufficient)\b', question, re.I):
        keywords |= {'essential', 'necessary', 'sufficient', 'dependent'}
    candidates, seen = [], set()
    for part in passages:
        page = part.get("page")
        if not isinstance(page, int) or page <= 0:
            continue
        text = " ".join(part.get("text", "").split())
        for sentence in source_sentences(text):
            if not 40 <= len(sentence) <= 900 or sentence in seen:
                continue
            normalized = unicodedata.normalize("NFKC", sentence)
            if _CAUSAL.search(question) and not _CAUSAL_DESIGN.search(normalized):
                continue
            strength = sum(weight for weight, pattern in _CUES if pattern.search(normalized))
            overlap = len(_words(sentence) & keywords)
            if not strength or (not overlap and not (overview and _CUES[0][1].search(normalized))):
                continue
            seen.add(sentence)
            candidates.append((strength + 2 * overlap, page, sentence))
    selected, used_pages = [], set()
    while candidates and len(selected) < 3:
        best = max(range(len(candidates)), key=lambda i: candidates[i][0] + (candidates[i][1] not in used_pages))
        _, page, text = candidates.pop(best)
        selected.append({"page": page, "text": text})
        used_pages.add(page)
    return selected


def experimental_context_passages(passages, question):
    """Keep negative controls and conditional interventions attached to their actual system."""
    if not re.search(r'\b(?:summ\w*|findings?|results?|knock\w*|modif\w*|delet\w*|mutan\w*|'
                     r'perturb\w*|disrupt\w*|experiment\w*|phenotyp\w*|production|what did)\b', question, re.I):
        return []
    candidates = []
    for part in passages:
        if type(part.get('page')) is not int or part['page'] < 1:
            continue
        body = re.split(r'(?im)^\s*(?:references|bibliography|literature cited)\s*$', part.get('text', ''), maxsplit=1)
        sentences = list(source_sentences(body[0]))
        for index, sentence in enumerate(sentences):
            if not 40 <= len(sentence) <= 1100:
                continue
            system = re.search(r'\b(?:mutant\w*|mutation\w*|strain\w*|clone\w*|cell line\w*|'
                               r'knock\w*|loss-of-function|deletion\w*|conditional)\b', sentence, re.I)
            qualifier = re.search(r'\b(?:failed|unable|did not|could not|loss-of-function|'
                                  r'conditional|only when|in (?:the )?(?:absence|presence))\b', sentence, re.I)
            if system and qualifier and sentence not in [row['text'] for row in candidates]:
                if re.search(r'\b(?:investigat\w*|test\w*|examin\w*|ask\w*|determin\w*)\b.{0,50}\bwhether\b', sentence, re.I):
                    following = sentences[index + 1:index + 3]
                    if not following:
                        continue
                    sentence = ' '.join([sentence, *following])
                    if len(sentence) > 1800:
                        continue
                candidates.append({'page': part['page'], 'text': sentence})
        if len(body) > 1:
            break
    return candidates[:4]


def statistical_context_passages(passages, question):
    """Retain original comparison labels with p-values, not an inferred significance verdict."""
    if not re.search(r'\b(?:compar\w*|versus|vs|differen\w*|significan\w*|trend\w*|vergleic\w*|unterschied\w*)\b', question, re.I):
        return []
    keywords = _words(question)
    candidates, seen = [], set()
    for part in passages:
        if type(part.get('page')) is not int or part['page'] < 1:
            continue
        for sentence in source_sentences(part.get('text', '')):
            if (not 40 <= len(sentence) <= 1000 or sentence in seen or
                    not re.search(r'\b[pq]\s*[=<>≤≥]\s*\d', sentence, re.I)):
                continue
            overlap = len(_words(sentence) & keywords)
            if not overlap:
                continue
            seen.add(sentence)
            candidates.append((overlap, len(candidates), {'page': part['page'], 'text': sentence}))
    return [p for _, _, p in sorted(candidates, key=lambda row: (-row[0], row[1]))[:5]]


def brief_overview_passages(passages, question):
    """A bounded introduction plus source qualifications for a short, untargeted overview."""
    from originrag.analysis.chat_commands import controls
    text = controls(question)
    if (not re.search(r'\b(?:summari[sz]e|summary|summarizing|zusammenfass\w*)\b', text)
            or not re.search(r'\b(?:brief\w*|short\w*|kurz\w*|[1-4]|one|two|three|four)\b', text)
            or re.search(r'\b(?:how|why|which|what|methods?|limitations?|cohorts?|figures?|tables?|'
                         r'sections?|supplement\w*|compare|comparison|wie|warum|welche\w*)\b', text)
            or re.search(r'\b(?:about|regarding|specifically|focusing|zu|über)\b', text)):
        return []
    usable = [p for p in passages if type(p.get('page')) is int and p['page'] > 0 and p.get('text')]
    if len(usable) <= 3:
        return []
    opening = [{**part, 'text': _EDITORIAL.sub('\n', part['text'])} for part in usable[:2]]
    if not 1200 <= sum(len(p['text']) for p in opening) <= 14000:
        return []
    selected = list(opening)
    for part in usable[2:]:
        heading = re.search(r'(?:^|\n)\s*(?:Discussion|Results and discussion|Conclusions?|Concluding remarks)\s*\n',
                            part['text'], re.I)
        if not heading:
            continue
        sentences = []
        for sentence in source_sentences(part['text'][heading.end():]):
            if len(' '.join(sentences + [sentence])) > 1600:
                break
            sentences.append(sentence)
            if len(sentences) == 3:
                break
        if sentences:
            selected.append({'page':part['page'], 'text':' '.join(sentences)})
        if len(selected) >= 4:
            break
    for part in interpretation_passages(usable, question) + experimental_context_passages(usable, question):
        if not any(p['page'] == part['page'] and part['text'] in ' '.join(p['text'].split()) for p in selected):
            selected.append(part)
    return selected
