"""Word-like paragraph controls, using a real editor and disposable documents."""

import pytest

from test_folio_browser import folio_browser as folio_browser, saved_document
from test_folio_document_tools_browser import (
    caret_at_end, download, import_docx, paragraph, seed, without_private_snapshot,
)
from test_folio_editing_polish_browser import select_contents
from test_folio_http import folio_server as folio_server


def settings(browser):
    browser.page.get_by_role('tab', name='Home', exact=True).click()
    browser.page.get_by_role('button', name='Paragraph settings', exact=True).click()
    return browser.page.get_by_role('dialog', name='Paragraph spacing', exact=True)


@pytest.mark.parametrize('special,sign', [('First line', 1), ('Hanging', -1)])
def test_indents_preview_persist_and_roundtrip_docx_without_snapshot(folio_browser, special, sign):
    b = folio_browser
    page, expect = b.page, b.expect
    editor = seed(b, [paragraph('A long paragraph. ' * 18), paragraph('Do not change this paragraph.')])
    caret_at_end(editor.locator('p').first)
    before = editor.evaluate('node => node.editor.getJSON()')
    dialog = settings(b)
    dialog.get_by_label('Left (pt)', exact=True).fill('36')
    dialog.get_by_label('Right (pt)', exact=True).fill('12.75')
    dialog.get_by_label('Special indent', exact=True).select_option(label=special)
    dialog.get_by_label('By (pt)', exact=True).fill('18')
    assert editor.evaluate('node => node.editor.getJSON()') == before
    assert float(dialog.locator('.folio-paragraph-preview p').evaluate('p => parseFloat(p.style.textIndent)')) == pytest.approx(sign * 6.3)
    dialog.get_by_role('button', name='Apply spacing', exact=True).click()
    expect(editor.locator('p').first).to_have_css('text-indent', f'{sign * 24}px')
    expect(editor.locator('p').first).to_have_css('margin-left', '48px')
    expect(editor.locator('p').first).to_have_css('margin-right', '17px')
    expect(editor.locator('p').last).to_have_css('text-indent', '0px')
    expect(page.locator('#folioSaveStatus')).to_have_text('Saved')
    page.reload()
    expect(editor.locator('p').first).to_have_css('text-indent', f'{sign * 24}px')
    raw = download(b, 'DOCX')
    import_docx(b, without_private_snapshot(raw))
    expect(editor.locator('p').first).to_have_css('margin-right', '17px')
    expect(editor.locator('p').first).to_have_css('text-indent', f'{sign * 24}px')


def test_mixed_selection_changes_only_requested_setting_and_has_atomic_undo(folio_browser):
    b = folio_browser
    first, second = paragraph('First'), paragraph('Second')
    first['attrs'] = {'indent': 2, 'spaceBefore': 4, 'firstLineIndent': -18}
    second['attrs'] = {'indentLeft': 12.75, 'spaceBefore': 7.92, 'firstLineIndent': 12}
    editor = seed(b, [first, second])
    before = editor.evaluate('node => node.editor.getJSON()')
    editor.press('ControlOrMeta+a')
    dialog = settings(b)
    b.expect(dialog.get_by_label('Left (pt)', exact=True)).to_have_value('')
    b.expect(dialog.get_by_label('Before (pt)', exact=True)).to_have_value('')
    b.expect(dialog.get_by_label('Special indent', exact=True)).to_have_value('')
    dialog.get_by_label('After (pt)', exact=True).fill('20')
    dialog.get_by_role('button', name='Apply spacing', exact=True).click()
    after = editor.evaluate('node => node.editor.getJSON()')
    for old, new in zip(before['content'], after['content']):
        assert new['attrs'] == {**old['attrs'], 'spaceAfter': 20}
    b.page.get_by_role('button', name='Quick undo', exact=True).click()
    assert editor.evaluate('node => node.editor.getJSON()') == before
    b.page.get_by_role('button', name='Quick redo', exact=True).click()
    assert editor.evaluate('node => node.editor.getJSON()') == after


def test_noop_cancel_and_invalid_inputs_do_not_change_document(folio_browser):
    b = folio_browser
    editor = seed(b, [paragraph('No unwanted changes')])
    caret_at_end(editor.locator('p'))
    before = editor.evaluate('node => node.editor.getJSON()')
    revision = saved_document(b)['revision']
    dialog = settings(b)
    dialog.get_by_role('button', name='Apply spacing', exact=True).click()
    assert saved_document(b)['revision'] == revision
    dialog = settings(b)
    dialog.get_by_label('Left (pt)', exact=True).fill('36')
    dialog.get_by_role('button', name='Cancel', exact=True).click()
    assert editor.evaluate('node => node.editor.getJSON()') == before
    dialog = settings(b)
    dialog.get_by_label('Right (pt)', exact=True).fill('999')
    dialog.get_by_role('button', name='Apply spacing', exact=True).click()
    b.expect(dialog).to_be_visible()
    assert editor.evaluate('node => node.editor.getJSON()') == before
    dialog.press('Escape')
    b.expect(b.page.get_by_role('button', name='Paragraph settings', exact=True)).to_be_focused()


def test_indent_buttons_preserve_first_line_and_selection_boundary(folio_browser):
    b = folio_browser
    first = paragraph('Selected')
    first['attrs'] = {'indentLeft': 12.75, 'firstLineIndent': -9, 'indentRight': 8}
    editor = seed(b, [first, paragraph('Next paragraph')])
    editor.evaluate('''node => {
      const editor = node.editor;
      editor.commands.setTextSelection({from: 1, to: editor.state.doc.child(0).nodeSize + 1});
    }''')
    b.page.get_by_role('button', name='Increase indent', exact=True).click()
    b.expect(editor.locator('p').first).to_have_css('margin-left', '65px')
    b.expect(editor.locator('p').last).to_have_css('margin-left', '0px')
    b.expect(editor.locator('p').first).to_have_css('text-indent', '-12px')
    b.page.get_by_role('button', name='Decrease indent', exact=True).click()
    b.expect(editor.locator('p').first).to_have_css('margin-left', '17px')


def test_column_selection_formats_only_selected_cells(folio_browser):
    b = folio_browser
    editor = seed(b, [{'type': 'table', 'content': [
        {'type': 'tableRow', 'content': [
            {'type': 'tableCell', 'content': [paragraph(f'Row {row} column {column}')]}
            for column in range(3)]} for row in range(3)]}])
    editor.locator('td p').nth(1).click(position={'x': 12, 'y': 10})
    assert editor.evaluate('n => n.editor.state.selection.$from.parent.textContent') == 'Row 0 column 1'
    b.page.get_by_role('tab', name='Table', exact=True).click()
    b.page.get_by_role('button', name='Select column', exact=True).click()
    b.expect(editor.locator('td.selectedCell')).to_have_count(3)
    dialog = settings(b)
    dialog.get_by_label('Left (pt)', exact=True).fill('12')
    dialog.get_by_label('After (pt)', exact=True).fill('16')
    dialog.get_by_role('button', name='Apply spacing', exact=True).click()
    for index in range(9):
        b.expect(editor.locator('td p').nth(index)).to_have_css('margin-left', '16px' if index % 3 == 1 else '0px')
    b.page.get_by_role('button', name='Quick undo', exact=True).click()
    for index in range(9):
        b.expect(editor.locator('td p').nth(index)).to_have_css('margin-left', '0px')


def test_table_click_fix_preserves_word_selection_and_keyboard_navigation(folio_browser):
    b = folio_browser
    editor = seed(b, [{'type': 'table', 'content': [
        {'type': 'tableRow', 'content': [
            {'type': 'tableCell', 'content': [paragraph('Alpha beta')]},
            {'type': 'tableCell', 'content': [paragraph('Gamma delta')]},
        ]}]}])
    editor.locator('td p').last.dblclick(position={'x': 12, 'y': 10})
    b.page.wait_for_function("() => getSelection().toString().trim() === 'Gamma'")
    b.page.get_by_role('button', name='Bold', exact=True).click()
    b.expect(editor.locator('td').last.locator('strong')).to_have_text('Gamma')
    b.expect(editor.locator('td').first.locator('strong')).to_have_count(0)
    editor.locator('td p').first.click(position={'x': 12, 'y': 10})
    editor.press('Tab')
    assert editor.evaluate('n => n.editor.state.selection.$from.parent.textContent') == 'Gamma delta'
    editor.press('Shift+Tab')
    assert editor.evaluate('n => n.editor.state.selection.$from.parent.textContent') == 'Alpha beta'


def test_enter_format_painter_and_remove_special_indent(folio_browser):
    b = folio_browser
    first = paragraph('Source formatting')
    first['attrs'] = {'indentLeft': 36, 'indentRight': 12, 'firstLineIndent': -18}
    editor = seed(b, [first, paragraph('Destination')])
    select_contents(editor.locator('p').first)
    b.page.get_by_role('button', name='Format painter', exact=True).click()
    select_contents(editor.locator('p').last)
    editor.dispatch_event('pointerup')
    b.expect(editor.locator('p').last).to_have_css('text-indent', '-24px')
    caret_at_end(editor.locator('p').last)
    editor.press('Enter')
    editor.press_sequentially('Continued paragraph')
    b.expect(editor.locator('p').last).to_have_css('text-indent', '-24px')
    dialog = settings(b)
    dialog.get_by_label('Special indent', exact=True).select_option('none')
    dialog.get_by_role('button', name='Apply spacing', exact=True).click()
    b.expect(editor.locator('p').last).to_have_css('text-indent', '0px')
    b.expect(editor.locator('p').last).to_have_css('margin-left', '48px')
    b.expect(editor.locator('p').first).to_have_css('text-indent', '-24px')


@pytest.mark.parametrize('width', [390, 1500])
def test_dialog_is_keyboard_accessible_and_fits_screen(folio_browser, width):
    b = folio_browser
    editor = seed(b, [paragraph('Small screen')])
    b.page.set_viewport_size({'width': width, 'height': 950})
    caret_at_end(editor.locator('p'))
    dialog = settings(b)
    dialog.get_by_label('Special indent', exact=True).select_option('hanging')
    dialog.get_by_label('By (pt)', exact=True).fill('12')
    bounds = dialog.bounding_box()
    assert bounds['x'] >= 0 and bounds['x'] + bounds['width'] <= width
    assert dialog.evaluate('node => node.scrollWidth <= node.clientWidth + 1')
    b.page.screenshot(path=str(b.tmp / f'paragraph-preview-{width}.png'))
    dialog.get_by_label('By (pt)', exact=True).press('Enter')
    b.expect(dialog).to_have_count(0)
    b.expect(editor.locator('p')).to_have_css('text-indent', '-16px')


def test_pasted_html_and_html_export_preserve_point_and_metric_indents(folio_browser):
    b = folio_browser
    editor = seed(b, [{'type': 'paragraph'}])
    result = editor.evaluate('''node => {
      const editor = node.editor;
      editor.view.pasteHTML('<p>Lead in</p><p style="margin-left:1.27cm;margin-right:12.75pt;text-indent:-.25in">Pasted from a document</p>');
      const first = editor.getJSON();
      editor.commands.setContent(editor.getHTML());
      return [first, editor.getJSON()];
    }''')
    assert result[0] == result[1]
    b.expect(editor.locator('p').nth(1)).to_have_css('margin-left', '48px')
    b.expect(editor.locator('p').nth(1)).to_have_css('margin-right', '17px')
    b.expect(editor.locator('p').nth(1)).to_have_css('text-indent', '-24px')
    b.expect(b.page.locator('#folioSaveStatus')).to_have_text('Saved')
    html = download(b, 'HTML').decode()
    assert 'margin-left:36' in html and 'margin-right:12.75pt' in html and 'text-indent:-18' in html
