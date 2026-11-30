"""Paragraph indents survive actual OOXML, not just Folio's embedded snapshot."""

import io

import pytest

from originrag.folio import paragraph, validate_content
from originrag.folio_docx import NS, import_docx, tag
from test_folio_docx_edges import exported, main_xml, package, without_snapshot


@pytest.mark.parametrize('word_attrs,expected', [
    ('w:left="255"', {'indentLeft': 12.75}),
    ('w:left="-240" w:right="365"', {'indentLeft': -12, 'indentRight': 18.25}),
    ('w:firstLine="425"', {'firstLineIndent': 21.25}),
    ('w:left="720" w:hanging="360"', {'indent': 1, 'firstLineIndent': -18}),
    ('w:firstLine="480" w:hanging="100"', {'firstLineIndent': -5}),
    ('w:firstLine="480" w:hanging="0"', {'firstLineIndent': 0}),
    ('w:start="250" w:left="100" w:end="300" w:right="100"',
     {'indentLeft': 12.5, 'indentRight': 15}),
])
def test_word_indents_are_not_rounded_to_half_inches_or_dropped(word_attrs, expected):
    raw = package(f'<w:p><w:pPr><w:ind {word_attrs}/></w:pPr><w:r><w:t>Indented</w:t></w:r></w:p>')
    imported, _ = import_docx(raw)
    node = imported['content']['content'][0]
    assert node['attrs'] == expected
    reopened, _ = import_docx(without_snapshot(exported(node)))
    assert reopened['content']['content'][0]['attrs'] == expected


@pytest.mark.parametrize('first', [-18.25, 0, 21.5])
def test_docx_export_writes_real_indentation_attributes(first):
    node = paragraph('Keep the formatting')
    node['attrs'] = {'indent': 2, 'indentLeft': 12.75, 'indentRight': -9.5, 'firstLineIndent': first}
    root = main_xml(exported(node))
    ind = root.find('.//w:pPr/w:ind', NS)
    assert ind.get(tag('w:left')) == '255'
    assert ind.get(tag('w:right')) == '-190'
    assert ind.get(tag('w:hanging' if first < 0 else 'w:firstLine')) == str(round(abs(first) * 20))
    assert ind.get(tag('w:firstLine' if first < 0 else 'w:hanging')) is None


@pytest.mark.parametrize('key', ['indentLeft', 'indentRight', 'firstLineIndent'])
@pytest.mark.parametrize('value', [True, '12', float('nan'), float('inf'), -289, 289])
def test_invalid_indents_are_rejected_not_silently_dropped(key, value):
    node = paragraph('Keep the draft safe')
    node['attrs'] = {key: value}
    with pytest.raises(ValueError, match='indent'):
        validate_content({'type': 'doc', 'content': [node]})


def test_style_inheritance_keeps_all_independent_indent_components():
    styles = '''<w:style w:type="paragraph" w:styleId="Base"><w:pPr>
      <w:ind w:left="250" w:right="360" w:hanging="180"/>
      </w:pPr></w:style><w:style w:type="paragraph" w:styleId="Child">
      <w:basedOn w:val="Base"/><w:pPr><w:ind w:right="0"/></w:pPr></w:style>'''
    raw = package('''<w:p><w:pPr><w:pStyle w:val="Child"/><w:ind w:left="300"/></w:pPr>
      <w:r><w:t>Inherited</w:t></w:r></w:p>''', styles=styles)
    imported, _ = import_docx(raw)
    assert imported['content']['content'][0]['attrs'] == {
        'indentLeft': 15, 'indentRight': 0, 'firstLineIndent': -9}


def test_unsupported_character_indents_and_out_of_range_values_are_reported():
    raw = package('''<w:p><w:pPr><w:ind w:left="99999" w:firstLineChars="200"/></w:pPr>
      <w:r><w:t>Keep text, report the limit</w:t></w:r></w:p>''')
    imported, warnings = import_docx(raw)
    assert imported['content']['content'][0]['attrs']['indent'] == 8
    assert any('character-unit' in w for w in warnings)
    assert any('indent' in w and 'limit' in w for w in warnings)


@pytest.mark.parametrize('first', [-18.25, 0, 21.5])
def test_independent_docx_reader_and_writer_preserve_indent_values(first):
    docx = pytest.importorskip('docx')
    from docx.shared import Pt

    node = paragraph('An independent DOCX check')
    node['attrs'] = {'indentLeft': 12.75, 'indentRight': 18.5, 'firstLineIndent': first}
    external = docx.Document(io.BytesIO(without_snapshot(exported(node))))
    formatting = external.paragraphs[0].paragraph_format
    assert formatting.left_indent.pt == 12.75
    assert formatting.right_indent.pt == 18.5
    assert formatting.first_line_indent.pt == first
    formatting.left_indent = Pt(-9.5)
    formatting.first_line_indent = Pt(-12.75)
    result = io.BytesIO()
    external.save(result)
    imported, _ = import_docx(result.getvalue())
    assert imported['content']['content'][0]['attrs'] == {
        'indentLeft': -9.5, 'indentRight': 18.5, 'firstLineIndent': -12.75}
