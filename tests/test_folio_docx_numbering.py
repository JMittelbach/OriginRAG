"""Word numbering overrides and restart rules in snapshot-free OOXML."""

import pytest

from originrag.folio import plain_text
from originrag.folio_docx import import_docx
from test_folio_docx_edges import exported, package, without_snapshot


def level(index, *, fmt='decimal', start=1, restart=None):
    return (f'<w:lvl w:ilvl="{index}"><w:start w:val="{start}"/>'
            + (f'<w:numFmt w:val="{fmt}"/>' if fmt is not None else '')
            + (f'<w:lvlRestart w:val="{restart}"/>' if restart is not None else '')
            + f'<w:lvlText w:val="%{index + 1}."/></w:lvl>')


def definitions(levels, override=''):
    return ('<w:abstractNum w:abstractNumId="0">' + levels + '</w:abstractNum>'
            '<w:num w:numId="7"><w:abstractNumId w:val="0"/>' + override + '</w:num>'
            '<w:num w:numId="8"><w:abstractNumId w:val="0"/></w:num>')


def item(value, *, index=0, numid=7, style=None):
    return ('<w:p><w:pPr>' + (f'<w:pStyle w:val="{style}"/>' if style else '')
            + f'<w:numPr><w:ilvl w:val="{index}"/><w:numId w:val="{numid}"/></w:numPr>'
            '</w:pPr><w:r><w:t>' + value + '</w:t></w:r></w:p>')


def lists(node):
    result = [node] if node['type'] in {'orderedList', 'bulletList'} else []
    for child in node.get('content', []):
        result.extend(lists(child))
    return result


@pytest.mark.parametrize('fmt,expected_kind,expected_type', [
    ('upperRoman', 'orderedList', 'I'), ('lowerLetter', 'orderedList', 'a'),
    ('bullet', 'bulletList', None), (None, 'orderedList', '1'),
])
def test_full_level_override_replaces_abstract_format_and_start_for_only_its_instance(fmt, expected_kind, expected_type):
    override = '<w:lvlOverride w:ilvl="0">' + level(0, fmt=fmt, start=4) + '</w:lvlOverride>'
    numbering = definitions(level(0, fmt='upperLetter', start=2), override)
    body = item('Override one') + item('Override two') + item('Original instance', numid=8)
    imported, _ = import_docx(package(body, numbering=numbering))
    override_list, original_list = imported['content']['content']
    assert override_list['type'] == expected_kind
    if expected_kind == 'orderedList':
        assert override_list['attrs']['start'] == 4
        assert override_list['attrs'].get('type', '1') == expected_type
    assert original_list['attrs'] == {'start': 2, 'type': 'A'}
    round_trip, _ = import_docx(without_snapshot(exported(*imported['content']['content'])))
    assert [(entry['type'], entry.get('attrs', {})) for entry in lists(round_trip['content'])] == [
        (entry['type'], entry.get('attrs', {})) for entry in lists(imported['content'])]


def test_start_override_takes_precedence_over_full_override_start():
    override = '<w:lvlOverride w:ilvl="0"><w:startOverride w:val="9"/>' + level(0, fmt='lowerRoman', start=4) + '</w:lvlOverride>'
    imported, _ = import_docx(package(item('Ninth'), numbering=definitions(level(0), override)))
    assert imported['content']['content'][0]['attrs'] == {'start': 9, 'type': 'i'}


def test_omitted_number_format_defaults_to_decimal_not_bullets():
    imported, _ = import_docx(package(item('Third'), numbering=definitions(level(0, fmt=None, start=3))))
    assert imported['content']['content'][0]['type'] == 'orderedList'
    assert imported['content']['content'][0]['attrs']['start'] == 3


@pytest.mark.parametrize('restart,expected_starts', [(0, [1, 2, 3]), (1, [1, 2, 1]), (None, [1, 1, 1])])
def test_nested_numbering_respects_never_restart_and_specific_ancestor(restart, expected_starts):
    numbering = definitions(level(0) + level(1, fmt='upperLetter') + level(2, fmt='lowerRoman', restart=restart))
    sequence = [(0, 'Parent one'), (1, 'Child one'), (2, 'Grandchild one'),
                (1, 'Child two'), (2, 'Grandchild two'), (0, 'Parent two'),
                (1, 'Child three'), (2, 'Grandchild three')]
    imported, _ = import_docx(package(''.join(item(text, index=index) for index, text in sequence), numbering=numbering))
    grandchild_lists = [entry for entry in lists(imported['content']) if entry.get('attrs', {}).get('type') == 'i']
    assert [entry['attrs']['start'] for entry in grandchild_lists] == expected_starts
    # Exporting the resolved lists must preserve actual displayed starts without
    # depending on Folio's private metadata or on retained Word numbering IDs.
    round_trip, _ = import_docx(without_snapshot(exported(*imported['content']['content'])))
    assert [entry['attrs']['start'] for entry in lists(round_trip['content'])
            if entry.get('attrs', {}).get('type') == 'i'] == expected_starts
    for _, text in sequence:
        assert text in plain_text(round_trip['content'])


def test_word_ignores_restart_in_level_override_and_retains_abstract_rule():
    # MS-OI29500 17.9.10 explicitly says Word ignores lvlRestart in overrides.
    override = '<w:lvlOverride w:ilvl="1">' + level(1, fmt='upperRoman', start=4, restart=1) + '</w:lvlOverride>'
    numbering = definitions(level(0) + level(1, fmt='upperLetter', restart=0), override)
    body = item('Parent one') + item('Fourth', index=1) + item('Parent two') + item('Fifth', index=1)
    imported, _ = import_docx(package(body, numbering=numbering))
    nested = [entry for entry in lists(imported['content']) if entry.get('attrs', {}).get('type') == 'I']
    assert [entry['attrs']['start'] for entry in nested] == [4, 5]


@pytest.mark.parametrize('style', ['ListBullet', 'ListBullet2', 'ListBullet3', 'ListNumber', 'ListNumber2', 'ListNumber3'])
def test_explicit_numid_zero_removes_numbering_even_for_builtin_list_styles(style):
    styles = (f'<w:style w:type="paragraph" w:styleId="{style}"><w:pPr>'
              '<w:numPr><w:numId w:val="7"/></w:numPr></w:pPr></w:style>')
    imported, _ = import_docx(package(item('Intentionally unnumbered', numid=0, style=style),
                                    numbering=definitions(level(0)), styles=styles))
    assert [node['type'] for node in imported['content']['content']] == ['paragraph']
    round_trip, _ = import_docx(without_snapshot(exported(*imported['content']['content'])))
    assert [node['type'] for node in round_trip['content']['content']] == ['paragraph']


@pytest.mark.parametrize('restart', ['-1', '8', '99', 'not-a-number'])
def test_invalid_or_nonpreceding_restart_uses_default_parent_restart(restart):
    numbering = definitions(level(0) + level(1, fmt='upperRoman', restart=restart))
    body = item('Parent one') + item('First', index=1) + item('Parent two') + item('First again', index=1)
    imported, _ = import_docx(package(body, numbering=numbering))
    nested = [entry for entry in lists(imported['content']) if entry.get('attrs', {}).get('type') == 'I']
    assert [entry['attrs']['start'] for entry in nested] == [1, 1]


def test_nonpreceding_valid_restart_is_ignored_and_earlier_ancestor_resets():
    numbering = definitions(level(0) + level(1, restart=7) + level(2, fmt='lowerRoman', restart=2))
    body = item('Parent one') + item('Middle', index=1) + item('First', index=2) + item('Parent two') + item('First again', index=2)
    imported, _ = import_docx(package(body, numbering=numbering))
    nested = [entry for entry in lists(imported['content']) if entry.get('attrs', {}).get('type') == 'i']
    assert [entry['attrs']['start'] for entry in nested] == [1, 1]


def test_start_only_override_does_not_change_other_instances_or_formats():
    override = '<w:lvlOverride w:ilvl="0"><w:startOverride w:val="7"/></w:lvlOverride>'
    numbering = definitions(level(0, fmt='upperLetter', start=3), override)
    imported, _ = import_docx(package(item('Seventh') + item('Third', numid=8), numbering=numbering))
    assert [entry['attrs'] for entry in imported['content']['content']] == [
        {'start': 7, 'type': 'A'}, {'start': 3, 'type': 'A'}]


def test_numbering_continues_after_an_explicitly_unnumbered_paragraph():
    styles = '''<w:style w:type="paragraph" w:styleId="ListNumber"><w:pPr>
      <w:numPr><w:numId w:val="7"/></w:numPr></w:pPr></w:style>'''
    body = item('Third') + item('No marker', numid=0, style='ListNumber') + item('Fourth')
    imported, _ = import_docx(package(body, numbering=definitions(level(0, start=3)), styles=styles))
    nodes = imported['content']['content']
    assert [node['type'] for node in nodes] == ['orderedList', 'paragraph', 'orderedList']
    assert nodes[0]['attrs']['start'] == 3 and nodes[2]['attrs']['start'] == 4
