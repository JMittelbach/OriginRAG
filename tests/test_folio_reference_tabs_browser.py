import io
import xml.etree.ElementTree as ET
import zipfile

import pytest

from test_folio_browser import folio_browser as folio_browser, saved_document
from test_folio_document_tools_browser import WORD, download, heading, paragraph, seed
from test_folio_http import folio_server as folio_server
from test_folio_word_ribbon_browser import capture


@pytest.mark.parametrize('width', [390, 1500, 2282])
def test_reference_tabs_layout_and_real_control_groups(folio_browser, width):
    b = folio_browser
    b.page.set_viewport_size({'width': width, 'height': 1000})
    seed(b, [heading('A familiar writing space'), paragraph('Your document stays at the centre.')])
    b.page.evaluate("document.documentElement.dataset.theme = 'dark'")
    groups = {
        'Insert': ['pages', 'tables', 'illustrations', 'links', 'comments', 'text', 'symbols'],
        'Layout': ['page-setup', 'indent', 'spacing', 'paragraph'],
        'Review': ['proofing', 'comments', 'editing'],
    }
    for tab, expected in groups.items():
        b.page.get_by_role('tab', name=tab, exact=True).click()
        ribbon = b.page.locator('#folioRibbon')
        assert ribbon.locator('.folio-ribbon-group').evaluate_all('(nodes) => nodes.map(n => n.dataset.group)') == expected
        assert ribbon.bounding_box()['height'] <= 104
        assert b.page.evaluate('document.documentElement.scrollWidth <= innerWidth')
        assert ribbon.evaluate('n => n.scrollHeight <= n.clientHeight + 1')
        ribbon.evaluate('n => n.scrollLeft = 0')
        b.page.mouse.move(8, 450)
        capture(b, f'folio-reference-{tab.lower()}-{width}.png')
    b.page.get_by_role('tab', name='Insert', exact=True).click()
    b.expect(b.page.locator('#folioRibbon').get_by_role('button', name='Delete table', exact=True)).to_have_count(0)


def test_layout_fields_apply_to_mixed_selection_and_preserve_every_other_attribute(folio_browser):
    b = folio_browser
    first, second = paragraph('First'), heading('Second')
    first['attrs'] = {'indent': 2, 'spaceBefore': 4, 'firstLineIndent': -18}
    second['attrs'].update(indentLeft=12.75, spaceBefore=7.92, firstLineIndent=12)
    editor = seed(b, [first, second])
    editor.press('ControlOrMeta+a')
    before = editor.evaluate('n => n.editor.getJSON()')
    b.page.get_by_role('tab', name='Layout', exact=True).click()
    left, after = b.page.get_by_label('Left (cm)', exact=True), b.page.get_by_label('After (pt)', exact=True)
    b.expect(left).to_have_value('')
    b.expect(left).to_have_attribute('placeholder', 'Mixed')
    b.expect(b.page.get_by_label('Before (pt)', exact=True)).to_have_value('')
    after.fill('7.92')
    after.press('Enter')
    updated = editor.evaluate('n => n.editor.getJSON()')
    for old, new in zip(before['content'], updated['content']):
        assert new['attrs'] == {**old['attrs'], 'spaceAfter': 7.92}
    b.page.get_by_role('button', name='Quick undo', exact=True).click()
    assert editor.evaluate('n => n.editor.getJSON()') == before
    b.page.get_by_role('button', name='Quick redo', exact=True).click()
    b.expect(b.page.locator('#folioSaveStatus')).to_have_text('Saved')
    assert editor.evaluate('(n, content) => n.editor.schema.nodeFromJSON(content).toJSON()', saved_document(b)['content']) == updated


@pytest.mark.parametrize('cm,pt', [('1.27', 36), ('-1.27', -36), ('10.16', 288), ('1.50', 42.52)])
def test_layout_centimetres_persist_and_export_correct_word_units(folio_browser, cm, pt):
    b = folio_browser
    editor = seed(b, [paragraph('Selected'), paragraph('Untouched')])
    editor.evaluate('n => n.editor.commands.setTextSelection({from: 1, to: n.editor.state.doc.child(0).nodeSize + 1})')
    b.page.get_by_role('tab', name='Layout', exact=True).click()
    control = b.page.get_by_label('Left (cm)', exact=True)
    control.fill(cm)
    control.press('Enter')
    b.expect(b.page.locator('#folioSaveStatus')).to_have_text('Saved')
    b.page.reload()
    nodes = editor.evaluate('n => n.editor.getJSON().content')
    assert nodes[0]['attrs']['indentLeft'] == pt
    assert nodes[1]['attrs']['indentLeft'] is None
    with zipfile.ZipFile(io.BytesIO(download(b, 'DOCX'))) as archive:
        root = ET.fromstring(archive.read('word/document.xml'))
        indent = root.find('.//w:body/w:p/w:pPr/w:ind', WORD)
        assert int(indent.get('{' + WORD['w'] + '}left')) == round(pt * 20)


def test_layout_invalid_cancel_and_noop_leave_document_unchanged(folio_browser):
    b = folio_browser
    node = paragraph('Unchanged')
    node['attrs'] = {'indentLeft': 12.75}
    editor = seed(b, [node])
    before, revision = editor.evaluate('n => n.editor.getJSON()'), saved_document(b)['revision']
    b.page.get_by_role('tab', name='Layout', exact=True).click()
    control = b.page.get_by_label('Left (cm)', exact=True)
    control.press('Enter')
    assert editor.evaluate('n => n.editor.getJSON()') == before
    control.fill('2.54')
    control.press('Escape')
    assert editor.evaluate('n => n.editor.getJSON()') == before
    for value in ['200', '-200', '']:
        control.fill(value)
        control.press('Enter')
        b.expect(control).to_have_attribute('aria-invalid', 'true')
        assert editor.evaluate('n => n.editor.getJSON()') == before
        control.press('Escape')
        b.expect(control).to_have_value('0.45')
    assert saved_document(b)['revision'] == revision


def test_layout_fields_follow_caret_and_disable_for_nonparagraph_selection(folio_browser):
    b = folio_browser
    first, second = paragraph('First'), paragraph('Second')
    first['attrs'], second['attrs'] = {'spaceAfter': 4}, {'spaceAfter': 18}
    editor = seed(b, [first, second, {'type': 'horizontalRule'}])
    b.page.get_by_role('tab', name='Layout', exact=True).click()
    after = b.page.get_by_label('After (pt)', exact=True)
    b.expect(after).to_have_value('4')
    editor.evaluate('n => n.editor.commands.setTextSelection(n.editor.state.doc.child(0).nodeSize + 1)')
    b.expect(after).to_have_value('18')
    editor.evaluate('''n => {
      let position;
      n.editor.state.doc.forEach((node, pos) => { if (node.type.name === 'horizontalRule') position = pos; });
      n.editor.commands.setNodeSelection(position);
    }''')
    b.expect(after).to_be_disabled()


def test_cover_page_inserts_without_replacing_draft_and_is_one_undo(folio_browser):
    b = folio_browser
    editor = seed(b, [paragraph('Original draft')])
    before = editor.evaluate('n => n.editor.getJSON()')
    editor.press('ControlOrMeta+a')
    b.page.get_by_role('tab', name='Insert', exact=True).click()
    b.page.get_by_role('button', name='Cover page', exact=True).click()
    dialog = b.page.get_by_role('dialog', name='Cover page', exact=True)
    dialog.get_by_label('Cover title', exact=True).fill('A <literal> title')
    dialog.get_by_label('Cover subtitle', exact=True).fill('A subtitle')
    dialog.get_by_label('Cover author', exact=True).fill('The author')
    dialog.get_by_role('button', name='Insert cover', exact=True).click()
    after = editor.evaluate('n => n.editor.getJSON()')
    assert [node['type'] for node in after['content']] == ['paragraph', 'paragraph', 'paragraph', 'pageBreak', 'paragraph']
    assert after['content'][-1] == before['content'][0]
    b.expect(editor.locator('p').first).to_have_text('A <literal> title')
    b.page.get_by_role('button', name='Quick undo', exact=True).click()
    assert editor.evaluate('n => n.editor.getJSON()') == before
    b.page.get_by_role('button', name='Quick redo', exact=True).click()
    b.expect(b.page.locator('#folioSaveStatus')).to_have_text('Saved')
    b.page.reload()
    assert editor.evaluate('n => n.editor.getJSON()') == after
    with zipfile.ZipFile(io.BytesIO(download(b, 'DOCX'))) as archive:
        root = ET.fromstring(archive.read('word/document.xml'))
        assert root.find('.//w:br', WORD).get('{' + WORD['w'] + '}type') == 'page'
        assert 'A <literal> title' in ''.join(root.itertext())


@pytest.mark.parametrize('cursor', [1, 7, 12])
def test_blank_page_preserves_text_and_places_cursor_on_new_page(folio_browser, cursor):
    b = folio_browser
    editor = seed(b, [paragraph('BeforeAfter')])
    editor.evaluate('(n, cursor) => n.editor.commands.setTextSelection(cursor)', cursor)
    before = editor.evaluate('n => n.editor.getJSON()')
    b.page.get_by_role('tab', name='Insert', exact=True).click()
    b.page.get_by_role('button', name='Blank page', exact=True).click()
    after = editor.evaluate('n => n.editor.getJSON()')
    assert sum(node['type'] == 'pageBreak' for node in after['content']) == (2 if cursor == 7 else 1)
    assert editor.evaluate('n => n.editor.state.doc.textContent') == 'BeforeAfter'
    assert editor.evaluate('''(n, cursor) => {
      const {selection, doc} = n.editor.state;
      if (selection.$from.parent.type.name !== 'paragraph' || selection.$from.parent.textContent) return false;
      if (cursor === 1) return selection.from === 1;
      if (cursor === 12) return selection.from === doc.content.size - 1;
      return doc.child(selection.$from.index(0) - 1).type.name === 'pageBreak' &&
        doc.child(selection.$from.index(0) + 1).type.name === 'pageBreak';
    }''', cursor)
    b.page.get_by_role('button', name='Quick undo', exact=True).click()
    assert editor.evaluate('n => n.editor.getJSON()') == before
    b.page.get_by_role('button', name='Quick redo', exact=True).click()
    b.expect(b.page.locator('#folioSaveStatus')).to_have_text('Saved')
    b.page.reload()
    assert editor.evaluate('n => n.editor.getJSON()') == after


@pytest.mark.parametrize('cursor,pages,blank', [(1, 2, 0), (7, 3, 1), (12, 2, 1)])
def test_blank_page_prints_exactly_one_new_empty_page(folio_browser, cursor, pages, blank):
    fitz = pytest.importorskip('fitz')
    b = folio_browser
    if b.page.context.browser.browser_type.name != 'chromium':
        pytest.skip('Browser PDF printing is only exposed by Chromium.')
    editor = seed(b, [paragraph('BeforeAfter')])
    editor.evaluate('(n, cursor) => n.editor.commands.setTextSelection(cursor)', cursor)
    b.page.get_by_role('tab', name='Insert', exact=True).click()
    b.page.get_by_role('button', name='Blank page', exact=True).click()
    with fitz.open(stream=b.page.pdf(prefer_css_page_size=True), filetype='pdf') as pdf:
        assert len(pdf) == pages
        assert not pdf[blank].get_text().strip()
        assert ''.join(page.get_text().strip() for page in pdf) == 'BeforeAfter'


def test_blank_page_rejects_table_insertion_without_modifying_table(folio_browser):
    b = folio_browser
    editor = seed(b, [{'type': 'table', 'content': [{'type': 'tableRow', 'content': [
        {'type': 'tableCell', 'content': [paragraph('A cell')]},
    ]}]}])
    editor.evaluate('n => n.editor.commands.setTextSelection(4)')
    before = editor.evaluate('n => n.editor.getJSON()')
    b.page.get_by_role('tab', name='Insert', exact=True).click()
    b.page.get_by_role('button', name='Blank page', exact=True).click()
    b.expect(b.page.locator('#folioNotice')).to_contain_text('body paragraph')
    assert editor.evaluate('n => n.editor.getJSON()') == before


def test_date_time_dialog_keeps_selection_cancel_and_undo(folio_browser):
    b = folio_browser
    editor = seed(b, [paragraph('Before DATE after')])
    editor.evaluate('n => n.editor.commands.setTextSelection({from: 8, to: 12})')
    b.page.get_by_role('tab', name='Insert', exact=True).click()
    b.page.get_by_role('button', name='Insert date', exact=True).click()
    dialog = b.page.get_by_role('dialog', name='Date and time', exact=True)
    dialog.get_by_role('button', name='Cancel', exact=True).click()
    b.expect(editor).to_have_text('Before DATE after')
    b.page.get_by_role('button', name='Insert date', exact=True).click()
    formats = dialog.get_by_label('Date and time format', exact=True)
    formats.select_option(index=1)
    value = formats.input_value()
    dialog.get_by_role('button', name='Insert date', exact=True).click()
    b.expect(editor).to_have_text('Before ' + value + ' after')
    b.page.get_by_role('button', name='Quick undo', exact=True).click()
    b.expect(editor).to_have_text('Before DATE after')


def test_review_comment_navigation_resolve_delete_and_reload(folio_browser):
    b = folio_browser
    editor = seed(b, [paragraph('A quoted passage')])
    editor.press('ControlOrMeta+a')
    b.page.get_by_role('tab', name='Review', exact=True).click()
    ribbon = b.page.locator('#folioRibbon')
    for label in ['Resolve selected comment', 'Delete selected comment', 'Next comment', 'Previous comment']:
        b.expect(ribbon.get_by_role('button', name=label, exact=True)).to_be_disabled()
    ribbon.get_by_role('button', name='Add comment', exact=True).click()
    pane = b.page.locator('#folioSidebar')
    for text in ['Check methods', 'Check figure']:
        pane.get_by_label('Comment text', exact=True).fill(text)
        pane.get_by_role('button', name='Add comment', exact=True).click()
    selected = pane.locator('.folio-comment[aria-current=true]')
    b.expect(selected).to_contain_text('Check figure')
    pane.get_by_label('Comment text', exact=True).fill('A note still being written')
    ribbon.get_by_role('button', name='Previous comment', exact=True).click()
    b.expect(selected).to_contain_text('Check methods')
    b.expect(selected).to_be_focused()
    b.expect(pane.get_by_label('Comment text', exact=True)).to_have_value('A note still being written')
    ribbon.get_by_role('button', name='Resolve selected comment', exact=True).click()
    b.expect(selected).to_contain_text('Resolved')
    b.expect(ribbon.get_by_role('button', name='Resolve selected comment', exact=True)).to_be_disabled()
    ribbon.get_by_role('button', name='Next comment', exact=True).click()
    b.expect(selected).to_contain_text('Check figure')
    ribbon.get_by_role('button', name='Next comment', exact=True).click()
    b.expect(selected).to_contain_text('Check methods')
    ribbon.get_by_role('button', name='Delete selected comment', exact=True).click()
    b.expect(selected).to_contain_text('Check figure')
    b.expect(pane.locator('.folio-comment')).to_have_count(1)
    b.expect(pane.get_by_label('Comment text', exact=True)).to_have_value('A note still being written')
    b.expect(b.page.locator('#folioSaveStatus')).to_have_text('Saved')
    b.page.reload()
    b.page.get_by_role('button', name='Comments', exact=True).click()
    b.expect(pane.locator('.folio-comment blockquote')).to_have_text('A quoted passage')
    b.expect(pane.locator('.folio-comment p')).to_have_text('Check figure')
    assert saved_document(b)['comments'][0]['resolved'] is False
    b.expect(editor).to_have_text('A quoted passage')
    pane.get_by_role('button', name='Close sidebar', exact=True).click()
    b.page.get_by_role('tab', name='Review', exact=True).click()
    b.expect(ribbon.get_by_role('button', name='Delete selected comment', exact=True)).to_be_disabled()
    ribbon.get_by_role('button', name='Next comment', exact=True).click()
    b.expect(selected).to_contain_text('Check figure')
    ribbon.get_by_role('button', name='Delete selected comment', exact=True).click()
    b.expect(pane.locator('.folio-comment')).to_have_count(0)
    b.expect(ribbon.get_by_role('button', name='Next comment', exact=True)).to_be_disabled()
    b.expect(ribbon.get_by_role('button', name='Delete selected comment', exact=True)).to_be_disabled()


def test_review_spelling_button_reflects_browser_toggle(folio_browser):
    b = folio_browser
    editor = seed(b, [paragraph('Spelling suggestions')])
    b.page.get_by_role('tab', name='Review', exact=True).click()
    button = b.page.get_by_role('button', name='Toggle spell check', exact=True)
    initial = editor.evaluate('n => n.spellcheck')
    b.expect(button).to_have_attribute('aria-pressed', str(initial).lower())
    button.click()
    assert editor.evaluate('n => n.spellcheck') is not initial
    b.expect(button).to_have_attribute('aria-pressed', str(not initial).lower())
    b.page.get_by_role('tab', name='Home', exact=True).click()
    b.page.get_by_role('tab', name='Review', exact=True).click()
    b.expect(button).to_have_attribute('aria-pressed', str(not initial).lower())
