import re


def reply_language(question: str) -> str:
    """Choose display language independently of query understanding and retrieval."""
    text = str(question or "").casefold()
    if re.search(r"\b(?:not in german|nicht auf deutsch|auf englisch|in english|به انگلیسی)\b", text):
        return "en"
    if re.search(r"\b(?:auf deutsch|in german|به آلمانی)\b", text):
        return "de"
    if re.search(r"\b(?:(?:in|auf) (?:farsi|persian|persisch)|به (?:زبان )?فارسی)\b", text):
        return "fa"
    if (len(re.findall(r'[\u0600-\u06ff]', text)) >= 3
            and (re.search(r'[پچژگکی]', text) or re.search(r'\b(?:را|درباره|است|لطفا|این|آن)\b', text))):
        return "fa"
    return "en"


def conversation_language_instruction(question: str) -> str:
    policy = ('English unless this question explicitly requests another language; '
              "do not inherit a previous answer's language.")
    language = reply_language(question)
    if language == 'fa':
        return ('Write the reply in Persian (Farsi, فارسی), using Persian script, not Latin transliteration. '
                'Keep gene names, Greek symbols, identifiers, URLs and verbatim source quotations unchanged. '
                'Answer the current question; do not copy the language of previous replies.')
    if language == 'de':
        return ('The current question explicitly requests German (Deutsch). '
                'Write the entire reply in German, including explanations and headings. '
                'Keep gene names, identifiers and verbatim source quotations unchanged. '
                "Do not copy the language of previous replies.")
    return policy
