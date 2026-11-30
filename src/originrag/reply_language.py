import re


def reply_language(question: str) -> str:
    """Choose display language independently of query understanding and retrieval."""
    text = str(question or "").casefold()
    if re.search(r"\b(?:not in german|nicht auf deutsch|auf englisch|in english)\b", text):
        return "en"
    return "de" if re.search(r"\b(?:auf deutsch|in german)\b", text) else "en"


def conversation_language_instruction(question: str) -> str:
    policy = ('English unless this question explicitly requests another language; '
              "do not inherit a previous answer's language.")
    if reply_language(question) == 'de':
        return ('The current question explicitly requests German (Deutsch). '
                'Write the entire reply in German, including explanations and headings. '
                'Keep gene names, identifiers and verbatim source quotations unchanged. '
                "Do not copy the language of previous replies.")
    return policy
