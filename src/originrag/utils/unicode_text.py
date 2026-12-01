"""Search-only equivalents. Original questions, quotations and PDFs stay intact."""

import re
import unicodedata


GREEK_NAMES = dict(zip(
    'αβγδεζηθικλμνξοπρστυφχψω',
    'alpha beta gamma delta epsilon zeta eta theta iota kappa lambda mu nu xi omicron pi rho sigma tau upsilon phi chi psi omega'.split(),
))
SEARCH_TRANSLATION = str.maketrans({
    **GREEK_NAMES, 'ς': 'sigma', 'ي': 'ی', 'ك': 'ک',
    **dict(zip('۰۱۲۳۴۵۶۷۸۹', '0123456789')),
    **dict(zip('٠١٢٣٤٥٦٧٨٩', '0123456789')),
    '\u00ad': '', '\u0640': '', '–': '-', '—': '-',
})


def fold_search_unicode(value: str) -> str:
    return unicodedata.normalize('NFKD', value).lower().translate(SEARCH_TRANSLATION)


def index_term_variants(term: str) -> list[str]:
    """Query raw Unicode FTS records as well as their normalized spellings."""
    variants = [term]
    # Only transliterate whole letter names or identifier suffixes, not words
    # such as 'deltavirus', 'capital' or 'thiamine'.
    for letter, name in GREEK_NAMES.items():
        if term == name or (len(name) >= 4 and re.search(re.escape(name) + r'\d*$', term)):
            variants.append(re.sub(re.escape(name) + r'(?=\d*$)', letter, term))
    if 'ی' in term or 'ک' in term:
        variants.extend([term.replace('ی', 'ي'), term.replace('ک', 'ك'),
                         term.replace('ی', 'ي').replace('ک', 'ك')])
    if any(c.isdigit() for c in term):
        variants.extend([term.translate(str.maketrans('0123456789', digits))
                         for digits in ('۰۱۲۳۴۵۶۷۸۹', '٠١٢٣٤٥٦٧٨٩')])
    return list(dict.fromkeys(variants))
