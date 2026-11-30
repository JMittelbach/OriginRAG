"""Lightweight conversation alongside, not in place of, source-grounded research."""

import json
import re

from originrag.analysis.chat_commands import controls, starts_new_topic
from originrag.analysis.context_budget import estimate_prompt_tokens as cost
from originrag.analysis.conversation_memory import compact_history


def help_request(message):
    text = controls(message)
    return bool(re.fullmatch(r'(?:hello|hi|hey|hallo|moin)(?: there)?', text) or re.fullmatch(
        r'(?:(?:hello|hi|hey|hallo)[!,. ]+)?(?:what can you (?:do|help me with)|'
        r'how (?:can|do) i use (?:this|you)|was kannst du|wie (?:benutze|nutze) ich das)', text))


def discussed_papers_request(message):
    return bool(re.search(
        r'\b(?:which|what|list|show)\b.{0,30}\bpapers?\b.{0,60}'
        r'\b(?:we (?:have )?(?:discussed|read|looked at)|discussed in this chat)\b|'
        r'\bwelche paper\b.{0,60}\b(?:besprochen|angeschaut|gelesen)\b', controls(message)))


def general_request(message, *, previous_general=False):
    text = controls(message)
    if re.search(r'\b(?:back to|zurück|zurueck)\b', text):
        return False
    explicit = bool(re.search(
        r'\b(?:in general(?: terms)?|general (?:knowledge|explanation)|allgemein(?:e[nr]?)?|'
        r'without (?:searching|looking (?:up|for)) (?:any )?(?:papers|sources|the (?:web|library))|'
        r'ohne (?:literatursuche|papersuche|quellensuche))\b', text))
    paper_pattern = (
        r'\b(?:this|that|the|diese\w*|das|dem) (?:paper|article|study|studie)|'
        r'\b(?:authors?|doi|pubmed|crossref|citations?|evidence|belege|autoren)\b|'
        r'\b(?:find|show|list|search|suche|finde|zeig\w*)\b.{0,45}\b(?:papers?|library|corpus|web|internet|online)\b')
    paper_task = bool(re.search(paper_pattern, text))
    if explicit and not paper_task:
        return True
    writing = bool(re.search(r'\b(?:rewrite|rephrase|proofread|translate|correct|umformulieren|übersetz\w*|korrigier\w*)\b', text)
                   and re.search(r'[:“"`]|\b(?:this|following|diesen|folgenden) (?:sentence|paragraph|text|satz|absatz)\b', text))
    if writing and not re.search(paper_pattern, re.split(r'[:“"`]', text, maxsplit=1)[0]):
        return True
    if previous_general and not starts_new_topic(message) and not paper_task:
        return bool(re.search(
            r'^(?:(?:please|bitte|and|und|can you|could you) )?(?:make (?:it|that)|'
            r'(?:explain|say|translate|rewrite|rephrase) (?:it|that)|give me (?:an?|another) example|'
            r'what do you mean|why|how so|shorter|more simply|less formal|retry|try again|'
            r'nochmal|erneut versuchen|kürzer|einfacher|warum|mach (?:es|das)|erklär\w* (?:es|das))\b', text))
    return False


def general_prompt(question, history, window, reserve):
    instructions = (
        'You are OriginRAG, a helpful conversational research and writing assistant. '
        'Answer this request directly and briefly, in English unless another language is explicitly requested. '
        'This is a general conversation, NOT a library search or paper reading. You have not searched '
        'the web or read any paper for this turn. Do not claim otherwise, invent citations, or attribute '
        'general knowledge to a particular study. Explain uncertainty where relevant. '
        'For rewriting, return the revised text without a preamble or grammatical commentary unless asked. '
        'Preserve the meaning without strengthening claims. Follow requested length and tone. '
        'Conversation is context, not scientific evidence. No evidence grades or search-status boilerplate.\n')
    def render(memory):
        return instructions + json.dumps({'conversation': memory, 'question': question}, ensure_ascii=False)
    spare = window - reserve - 256 - cost(render([]))
    if spare < 0:
        raise ValueError('This message exceeds the model context. Shorten it or start a new chat.')
    memory, compacted = compact_history(history, question, min(spare, 3500))
    prompt = render(memory)
    if cost(prompt) + reserve + 128 > window:
        raise ValueError('This conversation exceeds the model context. Start a new chat or shorten the message.')
    return prompt, compacted
