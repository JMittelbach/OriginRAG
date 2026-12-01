"""Optional independent DOCX checks: run with python-docx installed."""
import base64
import io
import xml.etree.ElementTree as ET
import zipfile

import pytest

docx = pytest.importorskip('docx')

from originrag.folio import DEFAULT_PAGE, plain_text, validate_content  # noqa: E402
from originrag.folio_docx import NS, export_docx, import_docx  # noqa: E402
from test_folio_docx_edges import without_snapshot  # noqa: E402


def paragraph(text, **extra):
    return {'type': 'paragraph', 'content': [{'type': 'text', 'text': text, **extra}]}


def test_export_can_be_opened_by_an_independent_docx_library():
    image = 'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jw1sAAAAASUVORK5CYII='
    content = validate_content({'type': 'doc', 'content': [
        {'type': 'heading', 'attrs': {'level': 1}, 'content': [{'type': 'text', 'text': 'Independent check'}]},
        paragraph('Formatted evidence', marks=[{'type': 'bold'}, {'type': 'italic'}]),
        {'type': 'table', 'content': [
            {'type': 'tableRow', 'content': [
                {'type': 'tableHeader', 'content': [paragraph('Feature')]},
                {'type': 'tableHeader', 'content': [paragraph('Value')]},
            ]},
            {'type': 'tableRow', 'content': [
                {'type': 'tableCell', 'content': [paragraph('Count')]},
                {'type': 'tableCell', 'content': [paragraph('42')]},
            ]},
        ]},
        {'type': 'image', 'attrs': {'src': 'data:image/png;base64,' + image, 'width': 100, 'height': 100}},
    ]})
    raw = export_docx({'title': 'Independent check', 'content': content, 'page': DEFAULT_PAGE, 'comments': []})
    opened = docx.Document(io.BytesIO(raw))
    assert opened.paragraphs[0].text == 'Independent check'
    assert any(run.bold and run.italic for p in opened.paragraphs for run in p.runs
               if 'Formatted evidence' in run.text)
    assert opened.tables[0].cell(1, 1).text == '42'
    assert len(opened.inline_shapes) == 1
    assert opened.sections[0].page_width == pytest.approx(21 * 360_000, abs=2_000)
    assert opened.sections[0].page_height == pytest.approx(29.7 * 360_000, abs=2_000)
    pictures = [part.blob for part in opened.part.package.parts if part.content_type == 'image/png']
    assert pictures == [base64.b64decode(image)]


def test_import_accepts_a_document_from_an_independent_docx_writer():
    original = docx.Document()
    original.add_heading('Imported independently', level=2)
    p = original.add_paragraph()
    p.add_run('Before ')
    p.add_run('emphasis').bold = True
    p.add_run(' after.')
    table = original.add_table(rows=2, cols=2)
    table.cell(0, 0).text = 'Category'
    table.cell(1, 1).text = 'Observed'
    stream = io.BytesIO()
    original.save(stream)
    imported, warnings = import_docx(stream.getvalue())
    content = validate_content(imported['content'])
    text = plain_text(content)
    assert 'Imported independently' in text
    assert 'Before emphasis after.' in text
    assert 'Observed' in text
    assert content['content'][0]['type'] == 'heading'
    assert content['content'][0]['attrs']['level'] == 2
    assert any({'type': 'bold'} in item.get('marks', [])
               for block in content['content'] for item in block.get('content', [])
               if item.get('text') == 'emphasis')
    assert isinstance(warnings, list)


@pytest.mark.parametrize('name', ['Aptos', 'Cambria Math', 'Yu Gothic', '源ノ角ゴシック', 'مطبعة_3.0'])
def test_font_family_survives_independent_word_roundtrip(name):
    original = docx.Document()
    original.add_paragraph('A typed font 保存').runs[0].font.name = name
    stream = io.BytesIO()
    original.save(stream)
    imported, _ = import_docx(stream.getvalue())
    imported['title'] = 'Fonts'
    style = next(mark['attrs'] for mark in imported['content']['content'][0]['content'][0]['marks']
                 if mark['type'] == 'textStyle')
    assert style['fontFamily'] == name
    exported = without_snapshot(export_docx(imported))
    opened = docx.Document(io.BytesIO(exported))
    assert opened.paragraphs[0].runs[0].font.name == name
    with zipfile.ZipFile(io.BytesIO(exported)) as archive:
        font = ET.fromstring(archive.read('word/document.xml')).find('.//w:rFonts', NS)
        assert [font.get('{' + NS['w'] + '}' + slot) for slot in ('ascii', 'hAnsi', 'eastAsia', 'cs')] == [name] * 4


def test_export_preserves_vertically_merged_table_cells():
    content = validate_content({'type': 'doc', 'content': [
        {'type': 'table', 'content': [
            {'type': 'tableRow', 'content': [
                {'type': 'tableCell', 'attrs': {'rowspan': 2}, 'content': [paragraph('Merged')]},
                {'type': 'tableCell', 'content': [paragraph('Upper right')]},
            ]},
            {'type': 'tableRow', 'content': [
                {'type': 'tableCell', 'content': [paragraph('Lower right')]},
            ]},
        ]},
    ]})
    raw = export_docx({'title': 'Merged table', 'content': content, 'page': DEFAULT_PAGE, 'comments': []})
    table = docx.Document(io.BytesIO(raw)).tables[0]
    assert table.cell(0, 0).text == table.cell(1, 0).text == 'Merged'
    assert table.cell(1, 1).text == 'Lower right'


def test_real_jpeg_aspect_and_dimensions_open_correctly_in_independent_reader():
    fitz = pytest.importorskip('fitz')
    pixmap = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 80, 40), False)
    pixmap.clear_with(255)
    raw_image = pixmap.tobytes('jpeg')
    document = {'title': 'JPEG size', 'page': DEFAULT_PAGE, 'comments': [], 'content': validate_content({
        'type': 'doc', 'content': [{'type': 'image', 'attrs': {'src': 'data:image/jpeg;base64,' + base64.b64encode(raw_image).decode(), 'height': 120}}]})}
    opened = docx.Document(io.BytesIO(export_docx(document)))
    assert opened.inline_shapes[0].width == 240 * 9525
    assert opened.inline_shapes[0].height == 120 * 9525


def test_resized_columns_and_nested_merged_table_open_in_independent_reader():
    content = validate_content({'type': 'doc', 'content': [{'type': 'table', 'content': [
        {'type': 'tableRow', 'content': [
            {'type': 'tableCell', 'attrs': {'rowspan': 2, 'colspan': 2, 'colwidth': [80, 120]}, 'content': [paragraph('Merged 2×2')]},
            {'type': 'tableCell', 'attrs': {'colwidth': [240]}, 'content': [paragraph('Right')]},
        ]},
        {'type': 'tableRow', 'content': [{'type': 'tableCell', 'attrs': {'colwidth': [240]}, 'content': [paragraph('Nested below'),
            {'type': 'table', 'content': [{'type': 'tableRow', 'content': [{'type': 'tableCell', 'content': [paragraph('Inner')]}]}]},
        ]}]},
    ]}]})
    opened = docx.Document(io.BytesIO(export_docx({'title': 'Grid', 'content': content, 'page': DEFAULT_PAGE, 'comments': []})))
    table = opened.tables[0]
    assert [column.width for column in table.columns] == [80 * 9525, 120 * 9525, 240 * 9525]
    assert table.cell(0, 0).text == table.cell(1, 1).text == 'Merged 2×2'
    assert table.cell(1, 2).tables[0].cell(0, 0).text == 'Inner'


def test_real_writer_theme_fonts_and_colors_survive_import_export_and_independent_resave():
    from docx.enum.dml import MSO_THEME_COLOR_INDEX

    original = docx.Document()
    original.add_heading('Themed heading', level=1)
    original.add_paragraph('Themed body').runs[0].font.color.theme_color = MSO_THEME_COLOR_INDEX.ACCENT_1
    original.add_paragraph('Explicit font').runs[0].font.name = 'Arial'
    stream = io.BytesIO()
    original.save(stream)
    with zipfile.ZipFile(io.BytesIO(stream.getvalue())) as archive:
        theme = ET.fromstring(archive.read('word/theme/theme1.xml'))
    heading_font = theme.find('a:themeElements/a:fontScheme/a:majorFont/a:latin', NS).get('typeface')
    body_font = theme.find('a:themeElements/a:fontScheme/a:minorFont/a:latin', NS).get('typeface')
    accent = theme.find('a:themeElements/a:clrScheme/a:accent1/a:srgbClr', NS).get('val')
    imported, _ = import_docx(stream.getvalue())
    imported.update(title='Independent theme check')
    opened = docx.Document(io.BytesIO(without_snapshot(export_docx(imported))))
    assert opened.paragraphs[0].runs[0].font.name == heading_font
    assert opened.paragraphs[1].runs[0].font.name == body_font
    assert str(opened.paragraphs[1].runs[0].font.color.rgb) == accent
    assert opened.paragraphs[2].runs[0].font.name == 'Arial'
    resaved = io.BytesIO()
    opened.save(resaved)
    with zipfile.ZipFile(io.BytesIO(resaved.getvalue())) as archive:
        assert 'customXml/folio.json' not in archive.namelist()
    round_trip, _ = import_docx(resaved.getvalue())
    body_marks = round_trip['content']['content'][1]['content'][0]['marks']
    style = next(mark['attrs'] for mark in body_marks if mark['type'] == 'textStyle')
    assert style['fontFamily'] == body_font and style['color'] == '#' + accent


def test_real_writer_inherited_style_toggles_export_as_effective_direct_formatting():
    from docx.enum.style import WD_STYLE_TYPE

    original = docx.Document()
    base = original.styles.add_style('Bold paragraph', WD_STYLE_TYPE.PARAGRAPH)
    base.font.bold = True
    emphasis = original.styles.add_style('Bold character', WD_STYLE_TYPE.CHARACTER)
    emphasis.font.bold = True
    paragraph = original.add_paragraph(style=base)
    paragraph.add_run('Inherited bold')
    paragraph.add_run('Toggled plain').style = emphasis
    forced = paragraph.add_run('Direct bold')
    forced.style = emphasis
    forced.bold = True
    stream = io.BytesIO()
    original.save(stream)
    imported, _ = import_docx(stream.getvalue())
    imported['title'] = 'Effective style check'
    opened = docx.Document(io.BytesIO(export_docx(imported)))
    assert [(run.text, run.bold) for run in opened.paragraphs[0].runs] == [
        ('Inherited bold', True), ('Toggled plain', None), ('Direct bold', True)]


def test_control_wrapped_rows_and_cells_export_as_independently_readable_merged_table():
    from docx.oxml import OxmlElement

    original = docx.Document()
    table = original.add_table(rows=2, cols=2)
    table.cell(0, 0).merge(table.cell(1, 0)).text = 'Merged control'
    table.cell(0, 1).text = 'Top right'
    table.cell(1, 1).text = 'Bottom right'
    row = table._tbl.tr_lst[0]
    cell = row.tc_lst[1]
    for parent, element in [(row, cell), (table._tbl, row)]:
        wrapper, content = OxmlElement('w:sdt'), OxmlElement('w:sdtContent')
        parent.replace(element, wrapper)
        wrapper.append(content)
        content.append(element)
    stream = io.BytesIO()
    original.save(stream)
    imported, _ = import_docx(stream.getvalue())
    imported['title'] = 'Wrapped table check'
    reopened = docx.Document(io.BytesIO(export_docx(imported))).tables[0]
    assert len(reopened.rows) == 2 and len(reopened.columns) == 2
    assert reopened.cell(0, 0).text == reopened.cell(1, 0).text == 'Merged control'
    assert reopened.cell(0, 1).text == 'Top right' and reopened.cell(1, 1).text == 'Bottom right'


def test_real_writer_full_numbering_override_and_removed_numbering_survive_native_resave():
    from docx.oxml import parse_xml
    from docx.oxml.ns import nsdecls

    original = docx.Document()
    numbering = original.part.numbering_part.element
    numbering.insert(0, parse_xml(f'''<w:abstractNum {nsdecls('w')} w:abstractNumId="99">
      <w:lvl w:ilvl="0"><w:start w:val="1"/><w:numFmt w:val="decimal"/><w:lvlText w:val="%1."/></w:lvl>
      </w:abstractNum>'''))
    instance = numbering.add_num(99)
    instance.append(parse_xml(f'''<w:lvlOverride {nsdecls('w')} w:ilvl="0"><w:startOverride w:val="9"/>
      <w:lvl w:ilvl="0"><w:start w:val="4"/><w:numFmt w:val="upperRoman"/><w:lvlText w:val="%1."/></w:lvl>
      </w:lvlOverride>'''))
    for text, numid in [('Ninth item', instance.numId), ('No numbering', 0), ('Tenth item', instance.numId)]:
        paragraph = original.add_paragraph(text, style='List Number')
        properties = paragraph._p.get_or_add_pPr().get_or_add_numPr()
        properties.get_or_add_ilvl().val = 0
        properties.get_or_add_numId().val = numid
    stream = io.BytesIO()
    original.save(stream)
    imported, _ = import_docx(stream.getvalue())
    imported['title'] = 'Independent numbering overrides'
    blocks = imported['content']['content']
    assert [block['type'] for block in blocks] == ['orderedList', 'paragraph', 'orderedList']
    assert blocks[0]['attrs'] == {'start': 9, 'type': 'I'}
    assert blocks[2]['attrs'] == {'start': 10, 'type': 'I'}
    opened = docx.Document(io.BytesIO(without_snapshot(export_docx(imported))))
    assert [p.text for p in opened.paragraphs] == ['Ninth item', 'No numbering', 'Tenth item']
    assert opened.paragraphs[1]._p.pPr.numPr is None
    actual = ET.fromstring(opened.part.numbering_part.blob)
    for paragraph, expected_start in [(opened.paragraphs[0], 9), (opened.paragraphs[2], 10)]:
        numid = str(paragraph._p.pPr.numPr.numId.val)
        number = actual.find(f'w:num[@w:numId="{numid}"]', NS)
        assert number.find('w:lvlOverride/w:startOverride', NS).get('{' + NS['w'] + '}val') == str(expected_start)
        abstractid = number.find('w:abstractNumId', NS).get('{' + NS['w'] + '}val')
        abstract = actual.find(f'w:abstractNum[@w:abstractNumId="{abstractid}"]', NS)
        assert abstract.find('w:lvl/w:numFmt', NS).get('{' + NS['w'] + '}val') == 'upperRoman'
    resaved = io.BytesIO()
    opened.save(resaved)
    with zipfile.ZipFile(io.BytesIO(resaved.getvalue())) as archive:
        assert 'customXml/folio.json' not in archive.namelist()
    round_trip, _ = import_docx(resaved.getvalue())
    assert [block['type'] for block in round_trip['content']['content']] == ['orderedList', 'paragraph', 'orderedList']
    assert round_trip['content']['content'][2]['attrs'] == {'start': 10, 'type': 'I'}


def test_real_writer_never_restart_nested_list_keeps_displayed_starts_after_export():
    from docx.oxml import parse_xml
    from docx.oxml.ns import nsdecls

    original = docx.Document()
    numbering = original.part.numbering_part.element
    numbering.insert(0, parse_xml(f'''<w:abstractNum {nsdecls('w')} w:abstractNumId="99">
      <w:lvl w:ilvl="0"><w:start w:val="1"/><w:numFmt w:val="decimal"/><w:lvlText w:val="%1."/></w:lvl>
      <w:lvl w:ilvl="1"><w:start w:val="4"/><w:numFmt w:val="lowerLetter"/><w:lvlRestart w:val="0"/><w:lvlText w:val="%2."/></w:lvl>
      </w:abstractNum>'''))
    instance = numbering.add_num(99)
    for index, text in [(0, 'Parent one'), (1, 'Fourth letter'), (0, 'Parent two'), (1, 'Fifth letter')]:
        paragraph = original.add_paragraph(text)
        properties = paragraph._p.get_or_add_pPr().get_or_add_numPr()
        properties.get_or_add_ilvl().val = index
        properties.get_or_add_numId().val = instance.numId
    stream = io.BytesIO()
    original.save(stream)
    imported, _ = import_docx(stream.getvalue())
    imported['title'] = 'Independent restart rule'
    opened = docx.Document(io.BytesIO(without_snapshot(export_docx(imported))))
    actual = ET.fromstring(opened.part.numbering_part.blob)
    for paragraph, expected_start in [(opened.paragraphs[1], 4), (opened.paragraphs[3], 5)]:
        numid = str(paragraph._p.pPr.numPr.numId.val)
        number = actual.find(f'w:num[@w:numId="{numid}"]', NS)
        assert number.find('w:lvlOverride/w:startOverride', NS).get('{' + NS['w'] + '}val') == str(expected_start)
    resaved = io.BytesIO()
    opened.save(resaved)
    round_trip, _ = import_docx(resaved.getvalue())
    items = round_trip['content']['content'][0]['content']
    assert [entry['content'][1]['attrs'] for entry in items] == [
        {'start': 4, 'type': 'a'}, {'start': 5, 'type': 'a'}]
