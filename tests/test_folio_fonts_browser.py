"""Font choices remain real formatting through editing, saving and Word export."""

import io
import xml.etree.ElementTree as ET
import zipfile

import pytest

from test_folio_browser import create_document, folio_browser as folio_browser, saved_document
from test_folio_document_tools_browser import WORD, download, import_docx, paragraph, seed, without_private_snapshot
from test_folio_http import folio_server as folio_server
from test_folio_word_ribbon_browser import capture


def family(browser):
    node = saved_document(browser)['content']['content'][0]['content'][0]
    return next(mark['attrs']['fontFamily'] for mark in node['marks'] if mark['type'] == 'textStyle')


def test_search_font_preserves_selection_undo_save_and_reload(folio_browser):
    b = folio_browser
    editor = seed(b, [paragraph('A sentence in a different typeface.')])
    editor.press('ControlOrMeta+a')
    b.page.get_by_role('button', name='Bold', exact=True).click()
    b.expect(editor.locator('strong')).to_have_text('A sentence in a different typeface.')
    field = b.page.get_by_label('Font family', exact=True)
    field.fill('georgia')
    b.page.get_by_role('option', name='Georgia', exact=True).click()
    b.expect(editor.locator('[style*="font-family: Georgia"]')).to_have_text('A sentence in a different typeface.')
    b.page.get_by_role('button', name='Quick undo', exact=True).click()
    b.expect(editor.locator('[style*="font-family: Georgia"]')).to_have_count(0)
    b.expect(editor.locator('strong')).to_have_text('A sentence in a different typeface.')
    b.page.get_by_role('button', name='Quick redo', exact=True).click()
    b.expect(b.page.locator('#folioSaveStatus')).to_have_text('Saved')
    assert family(b) == 'Georgia'
    b.page.reload()
    b.expect(editor.locator('[style*="font-family: Georgia"]')).to_have_text('A sentence in a different typeface.')
    editor.locator('span').first.click()
    b.expect(field).to_have_value('Georgia')


@pytest.mark.parametrize('theme,width', [('dark', 1500), ('light', 390)])
def test_font_catalog_preview_and_popup_fit_screen(folio_browser, theme, width):
    b = folio_browser
    create_document(b)
    b.page.evaluate('theme => document.documentElement.dataset.theme = theme', theme)
    b.page.set_viewport_size({'width': width, 'height': 850})
    field = b.page.get_by_label('Font family', exact=True)
    field.click()
    assert b.page.get_by_role('option').count() >= 210
    for name in ['Aptos', 'Calibri', 'Cambria Math', 'Garamond', 'Wingdings', 'Yu Mincho', 'Helvetica Neue']:
        option = b.page.get_by_role('option', name=name, exact=True)
        b.expect(option.locator('.folio-font-name')).to_have_text(name)
        b.expect(option.locator('.folio-font-sample')).to_have_text('AaBb')
    rect = b.page.locator('.folio-font-popup').bounding_box()
    assert 0 <= rect['x'] and rect['x'] + rect['width'] <= width
    assert 0 <= rect['y'] and rect['y'] + rect['height'] <= 850
    capture(b, f'folio-fonts-{theme}-{width}.png')
    b.page.get_by_role('tab', name='Insert', exact=True).click()
    b.expect(b.page.locator('.folio-font-popup')).to_have_count(0)


def test_keyboard_and_custom_font_names_survive_docx(folio_browser):
    b = folio_browser
    editor = seed(b, [paragraph('Unicode font names survive 保存.')])
    editor.press('ControlOrMeta+a')
    field = b.page.get_by_label('Font family', exact=True)
    field.fill('Noto')
    field.press('ArrowDown')
    field.press('ArrowDown')
    b.expect(field).to_have_attribute('aria-activedescendant', 'folioFontOption1')
    field.press('Escape')
    b.expect(field).to_have_value('Arial')
    b.expect(field).to_be_focused()
    field.press('Tab')
    b.expect(b.page.get_by_label('Font size', exact=True)).to_be_focused()
    field.fill('Folio Missing 日本語')
    field.press('Enter')
    assert editor.locator('span').evaluate('node => node.style.fontFamily.replaceAll(String.fromCharCode(34), "")') == 'Folio Missing 日本語'
    b.expect(b.page.locator('#folioNotice')).to_contain_text('fallback font')
    b.expect(b.page.locator('#folioSaveStatus')).to_have_text('Saved')
    assert family(b) == 'Folio Missing 日本語'
    raw = download(b, 'DOCX')
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        fonts = ET.fromstring(archive.read('word/document.xml')).find('.//w:rFonts', WORD)
        for slot in ('ascii', 'hAnsi', 'eastAsia', 'cs'):
            assert fonts.get('{' + WORD['w'] + '}' + slot) == 'Folio Missing 日本語'
    import_docx(b, without_private_snapshot(raw))
    assert family(b) == 'Folio Missing 日本語'
    b.page.get_by_role('tab', name='Home', exact=True).click()
    editor.locator('span').first.click()
    b.expect(field).to_have_value('Folio Missing 日本語')


def test_typed_font_at_cursor_is_used_for_new_text_and_invalid_css_rejected(folio_browser):
    b = folio_browser
    editor = create_document(b)
    field = b.page.get_by_label('Font family', exact=True)
    for invalid in ['inherit', 'Arial; color:red', '<script>alert(1)</script>', 'Arial, serif']:
        field.fill(invalid)
        field.press('Enter')
        b.expect(b.page.locator('.folio-font-status')).to_contain_text('Enter a font family name')
        b.expect(field).to_be_focused()
    field.fill('Courier New')
    field.press('Enter')
    editor.press_sequentially('New text uses this font.')
    b.expect(editor.locator('span')).to_have_text('New text uses this font.')
    b.expect(b.page.locator('#folioSaveStatus')).to_have_text('Saved')
    assert family(b) == 'Courier New'


def test_local_fonts_require_explicit_click_and_deduplicate_families(folio_browser):
    b = folio_browser
    b.page.add_init_script('''
      window.fontRequests = 0;
      window.queryLocalFonts = async () => {
        window.fontRequests++;
        return [{family:'Local Research Sans'}, {family:'Local Research Sans'}, {family:'字體示例'},
          {family:'<img src=x onerror=alert(1)>'}];
      };
    ''')
    create_document(b)
    field = b.page.get_by_label('Font family', exact=True)
    field.click()
    assert b.page.evaluate('fontRequests') == 0
    b.page.get_by_role('button', name='Find fonts on this computer', exact=True).click()
    assert b.page.evaluate('fontRequests') == 1
    field.fill('Local Research')
    b.expect(b.page.get_by_role('option', name='Local Research Sans', exact=True)).to_have_count(1)
    field.fill('字體示例')
    b.expect(b.page.get_by_role('option', name='字體示例', exact=True)).to_have_count(1)
    assert not b.page.locator('.folio-font-popup img').count()


@pytest.mark.parametrize('name', ['123 Serif', "Research O'Brien"])
def test_custom_fonts_requiring_css_quotes(folio_browser, name):
    b = folio_browser
    editor = seed(b, [paragraph('Keep the family name.')])
    editor.press('ControlOrMeta+a')
    field = b.page.get_by_label('Font family', exact=True)
    field.fill(name)
    field.press('Enter')
    assert editor.locator('span').evaluate('node => node.style.fontFamily.replaceAll(String.fromCharCode(34), "")') == name
    b.expect(b.page.locator('#folioSaveStatus')).to_have_text('Saved')
    assert family(b).strip('"') == name
    b.page.reload()
    editor.locator('span').first.click()
    b.expect(field).to_have_value(name)


def test_permission_failure_and_late_response_after_closing_are_safe(folio_browser):
    b = folio_browser
    b.page.add_init_script('''
      window.queryLocalFonts = async () => { throw new DOMException('Denied', 'NotAllowedError'); };
    ''')
    create_document(b)
    field = b.page.get_by_label('Font family', exact=True)
    field.click()
    b.page.get_by_role('button', name='Find fonts on this computer', exact=True).click()
    b.expect(b.page.locator('.folio-font-status')).to_contain_text('Font access was not allowed')
    b.page.evaluate('''() => {
      window.queryLocalFonts = () => new Promise(resolve => window.finishFonts = resolve);
    }''')
    b.page.get_by_role('button', name='Find fonts on this computer', exact=True).click()
    b.page.get_by_role('tab', name='Insert', exact=True).click()
    b.page.evaluate('window.finishFonts([{family:"Delayed Font"}])')
    b.expect(b.page.locator('.folio-font-popup')).to_have_count(0)
    b.page.get_by_role('tab', name='Home', exact=True).click()
    field.fill('Georgia')
    b.expect(b.page.get_by_role('option', name='Georgia', exact=True)).to_be_visible()
