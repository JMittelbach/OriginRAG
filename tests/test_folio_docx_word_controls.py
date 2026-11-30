"""Native OOXML content-control fixtures, deliberately without Folio metadata."""

from originrag.folio import plain_text
from originrag.folio_docx import import_docx
from test_folio_docx_edges import exported, package, without_snapshot


def text(value):
    return f'<w:p><w:r><w:t>{value}</w:t></w:r></w:p>'


def control(content):
    return ('<w:sdt><w:sdtPr><w:alias w:val="Not displayed"/>'
            '<w:tag w:val="Hidden metadata"/></w:sdtPr><w:sdtContent>'
            + content + '</w:sdtContent></w:sdt>')


def test_row_and_cell_content_controls_keep_table_grid_and_nested_table_boundaries():
    nested = '<w:tbl><w:tr><w:tc>' + text('Inner cell') + '</w:tc></w:tr></w:tbl>'
    first = '<w:tr>' + control('<w:tc><w:tcPr><w:vMerge w:val="restart"/></w:tcPr>'
                              + text('Merged') + '</w:tc>') + '<w:tc>' + nested + '</w:tc></w:tr>'
    second = '<w:tr><w:tc><w:tcPr><w:vMerge/></w:tcPr><w:p/></w:tc>' + control(
        '<w:tc>' + text('Last cell') + '</w:tc>') + '</w:tr>'
    body = control('<w:tbl><w:tblGrid><w:gridCol w:w="1800"/><w:gridCol w:w="3600"/>'
                   '</w:tblGrid>' + control(first) + second + '</w:tbl>')
    imported, warnings = import_docx(package(body))
    table = imported['content']['content'][0]
    assert len(table['content']) == 2
    first_cells = table['content'][0]['content']
    assert first_cells[0]['attrs'] == {'colspan': 1, 'rowspan': 2, 'colwidth': [120]}
    assert first_cells[1]['content'][0]['type'] == 'table'
    assert len(first_cells[1]['content'][0]['content']) == 1
    assert table['content'][1]['content'][0]['attrs']['colwidth'] == [240]
    assert 'Hidden metadata' not in plain_text(imported['content'])
    assert sum('content controls' in warning for warning in warnings) == 1
    round_trip, _ = import_docx(without_snapshot(exported(table)))
    assert 'Merged' in plain_text(round_trip['content'])
    assert 'Inner cell' in plain_text(round_trip['content'])
    assert 'Last cell' in plain_text(round_trip['content'])
    assert round_trip['content']['content'][0]['content'][0]['content'][0]['attrs']['rowspan'] == 2


def test_control_wrappers_do_not_split_contiguous_numbered_list_items():
    numbering = ('<w:abstractNum w:abstractNumId="0"><w:lvl w:ilvl="0">'
                 '<w:start w:val="4"/><w:numFmt w:val="decimal"/></w:lvl></w:abstractNum>'
                 '<w:num w:numId="7"><w:abstractNumId w:val="0"/></w:num>')
    def item(value):
        return ('<w:p><w:pPr><w:numPr><w:numId w:val="7"/></w:numPr></w:pPr>'
                '<w:r><w:t>' + value + '</w:t></w:r></w:p>')
    imported, _ = import_docx(package(item('First') + control(item('Second')) + item('Third'), numbering=numbering))
    blocks = imported['content']['content']
    assert len(blocks) == 1
    assert blocks[0]['attrs']['start'] == 4
    assert len(blocks[0]['content']) == 3


def test_inline_custom_xml_and_content_controls_keep_only_displayed_content():
    # Even an unexpected text-like child in control properties is not body text.
    body = ('<w:p><w:r><w:t>Before </w:t></w:r><w:customXml><w:customXmlPr>'
            '<w:r><w:t>NOT CONTENT</w:t></w:r></w:customXmlPr>'
            + control('<w:r><w:rPr><w:b/></w:rPr><w:t>visible</w:t></w:r>')
            + '</w:customXml><w:r><w:t> after</w:t></w:r></w:p>')
    imported, warnings = import_docx(package(body))
    assert plain_text(imported['content']).strip() == 'Before visible after'
    assert imported['content']['content'][0]['content'][1]['marks'] == [{'type': 'bold'}]
    assert any('Custom XML wrappers' in warning for warning in warnings)


def test_table_custom_xml_wrappers_keep_rows_and_cells_in_document_order():
    body = ('<w:customXml><w:tbl><w:customXml><w:tr><w:customXml><w:tc>'
            + text('First') + '</w:tc></w:customXml><w:tc>' + text('Second')
            + '</w:tc></w:tr></w:customXml></w:tbl></w:customXml>')
    imported, _ = import_docx(package(body))
    cells = imported['content']['content'][0]['content'][0]['content']
    assert [plain_text({'type': 'doc', 'content': cell['content']}).strip() for cell in cells] == ['First', 'Second']
