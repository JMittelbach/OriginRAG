"""Word-like interactions use real browser controls and isolated fixture documents."""

import pytest

from test_folio_browser import folio_browser as folio_browser, saved_document
from test_folio_document_tools_browser import paragraph, seed
from test_folio_editing_polish_browser import select_contents
from test_folio_http import folio_server as folio_server


def test_double_click_format_painter_repeats_preserves_links_and_undo(folio_browser):
    browser = folio_browser
    page, expect = browser.page, browser.expect
    editor = seed(browser, [
        {'type': 'paragraph', 'content': [{'type': 'text', 'text': 'Source', 'marks': [
            {'type': 'bold'}, {'type': 'textStyle', 'attrs': {'fontSize': '18pt'}}]}]},
        paragraph('First destination'),
        {'type': 'heading', 'attrs': {'level': 2}, 'content': [{'type': 'text',
            'text': 'Second destination', 'marks': [{'type': 'italic'},
                {'type': 'link', 'attrs': {'href': 'https://example.org/preserved'}}]}]},
        paragraph('Untouched destination'),
    ])
    before = saved_document(browser)
    select_contents(editor.locator('p').first)
    expect(page.get_by_role('button', name='Bold', exact=True)).to_have_attribute('aria-pressed', 'true')
    painter = page.get_by_role('button', name='Format painter', exact=True)
    painter.dblclick()
    expect(painter).to_have_attribute('aria-pressed', 'true')
    expect(painter).to_have_attribute('data-repeat', 'true')
    assert saved_document(browser)['revision'] == before['revision']
    expect(editor.locator('strong')).to_have_text('Source')

    for target in [editor.locator('p').nth(1), editor.locator('h2')]:
        select_contents(target)
        editor.dispatch_event('pointerup')
        expect(target.locator('strong')).to_have_count(1)
        expect(painter).to_have_attribute('data-repeat', 'true')
    expect(editor.locator('h2 a')).to_have_attribute('href', 'https://example.org/preserved')
    expect(editor.locator('h2 em')).to_have_count(0)
    expect(editor.locator('h2 [style*="font-size: 18pt"]')).to_have_count(1)

    page.get_by_role('button', name='Quick undo', exact=True).click()
    expect(editor.locator('h2 em')).to_have_text('Second destination')
    expect(editor.locator('p').nth(1).locator('strong')).to_have_text('First destination')
    page.get_by_role('button', name='Quick undo', exact=True).click()
    expect(editor.locator('p').nth(1).locator('strong')).to_have_count(0)
    page.keyboard.press('Escape')
    expect(painter).to_have_attribute('aria-pressed', 'false')
    expect(painter).to_have_attribute('data-repeat', 'false')
    select_contents(editor.locator('p').last)
    editor.dispatch_event('pointerup')
    expect(editor.locator('p').last.locator('strong')).to_have_count(0)


def test_format_painter_single_use_and_document_switch_reset(folio_browser):
    page, expect = folio_browser.page, folio_browser.expect
    editor = seed(folio_browser, [
        {'type': 'paragraph', 'content': [{'type': 'text', 'text': 'Source', 'marks': [{'type': 'bold'}]}]},
        paragraph('First'), paragraph('Second')])
    select_contents(editor.locator('p').first)
    expect(page.get_by_role('button', name='Bold', exact=True)).to_have_attribute('aria-pressed', 'true')
    painter = page.get_by_role('button', name='Format painter', exact=True)
    painter.click()
    select_contents(editor.locator('p').nth(1))
    editor.dispatch_event('pointerup')
    expect(editor.locator('p').nth(1).locator('strong')).to_have_text('First')
    expect(painter).to_have_attribute('aria-pressed', 'false')
    select_contents(editor.locator('p').last)
    editor.dispatch_event('pointerup')
    expect(editor.locator('p').last.locator('strong')).to_have_count(0)
    painter.dblclick()
    expect(painter).to_have_attribute('data-repeat', 'true')
    page.get_by_role('tab', name='Insert', exact=True).click()
    page.get_by_role('tab', name='Home', exact=True).click()
    expect(painter).to_have_attribute('data-repeat', 'true')
    editor.press('Control+h')
    page.get_by_role('textbox', name='Replace with').press('Escape')
    expect(painter).to_have_attribute('aria-pressed', 'false')
    painter.dblclick()
    expect(painter).to_have_attribute('data-repeat', 'true')
    page.get_by_role('tab', name='File', exact=True).click()
    page.get_by_role('button', name='New document', exact=True).click()
    expect(painter).to_have_attribute('aria-pressed', 'false')
    expect(painter).to_have_attribute('data-repeat', 'false')


@pytest.mark.parametrize('width', [390, 1500])
def test_ribbon_keyboard_navigation_preserves_selection_and_skips_disabled(folio_browser, width):
    browser = folio_browser
    page, expect = browser.page, browser.expect
    editor = seed(browser, [paragraph('Selected words'), paragraph('Keep this paragraph')])
    page.set_viewport_size({'width': width, 'height': 1000})
    before = saved_document(browser)
    select_contents(editor.locator('p').first)
    expect(page.locator('#folioWordCount')).to_have_text('2 of 5 words')
    editor.press('Alt+F10')
    expect(page.get_by_role('tab', name='Home', exact=True)).to_be_focused()
    page.keyboard.press('ArrowDown')
    painter = page.get_by_role('button', name='Format painter', exact=True)
    expect(page.get_by_role('button', name='Paste', exact=True)).to_be_focused()
    page.keyboard.press('ArrowRight')
    expect(page.get_by_role('button', name='Cut', exact=True)).to_be_focused()
    page.keyboard.press('ArrowRight')
    expect(page.get_by_role('button', name='Copy', exact=True)).to_be_focused()
    page.keyboard.press('ArrowRight')
    expect(painter).to_be_focused()
    page.keyboard.press('ArrowRight')
    font = page.get_by_label('Font family', exact=True)
    expect(font).to_be_focused()
    page.keyboard.press('Tab')
    size = page.get_by_role('spinbutton', name='Font size', exact=True)
    expect(size).to_be_focused()
    size.press('ArrowLeft')
    expect(size).to_be_focused()  # Arrows in fields still edit those fields.
    size.press('Escape')
    expect(editor).to_be_focused()
    expect(page.locator('#folioWordCount')).to_have_text('2 of 5 words')
    assert saved_document(browser)['revision'] == before['revision']

    editor.press('Alt+F10')
    page.keyboard.press('ArrowDown')
    page.keyboard.press('ArrowLeft')
    expect(page.get_by_role('button', name='Document outline', exact=True)).to_be_focused()
    page.keyboard.press('Control+ArrowLeft')
    expect(page.get_by_role('button', name='Styles pane', exact=True)).to_be_focused()
    page.keyboard.press('Control+ArrowLeft')
    expect(page.get_by_role('button', name='Normal', exact=True)).to_be_focused()
    page.keyboard.press('Escape')
    expect(editor).to_be_focused()
    editor.press('ControlOrMeta+b')
    expect(editor.locator('p').first.locator('strong')).to_have_text('Selected words')
    expect(editor.locator('p').last.locator('strong')).to_have_count(0)
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth + 1')
    editor.evaluate('node => node.editor.commands.setTextSelection(1)')
    editor.press('Alt+F10')
    page.keyboard.press('ArrowDown')
    page.keyboard.press('ArrowRight')
    expect(painter).to_be_focused()  # Empty selections disable Cut and Copy.


def test_control_h_opens_replace_and_preserves_existing_search(folio_browser):
    browser = folio_browser
    page, expect = browser.page, browser.expect
    editor = seed(browser, [paragraph('Cat'), paragraph('Cat'), paragraph('cat')])
    revision = saved_document(browser)['revision']
    select_contents(editor.locator('p').nth(1))
    expect(page.locator('#folioWordCount')).to_have_text('1 of 3 words')
    editor.press('Control+h')
    find = page.get_by_role('searchbox', name='Find text')
    replace = page.get_by_role('textbox', name='Replace with')
    expect(replace).to_be_focused()
    expect(find).to_have_value('Cat')
    expect(page.locator('#folioSidebar [role=status]')).to_have_text('2 of 3 matches')
    replace.fill('Dog')
    page.get_by_label('Match case', exact=True).check()
    page.get_by_label('Whole words', exact=True).check()
    replace.press('ControlOrMeta+f')
    expect(find).to_be_focused()
    find.press('Control+h')
    expect(replace).to_be_focused()
    expect(replace).to_have_value('Dog')
    expect(find).to_have_value('Cat')
    expect(page.get_by_label('Match case', exact=True)).to_be_checked()
    expect(page.get_by_label('Whole words', exact=True)).to_be_checked()
    assert saved_document(browser)['revision'] == revision
    page.get_by_role('button', name='Replace all', exact=True).click()
    expect(editor.locator('p')).to_have_text(['Dog', 'Dog', 'cat'])
    page.get_by_role('button', name='Quick undo', exact=True).click()
    expect(editor.locator('p')).to_have_text(['Cat', 'Cat', 'cat'])


def test_replace_shortcut_does_not_capture_title_dialog_or_system_meta_h(folio_browser):
    page, expect = folio_browser.page, folio_browser.expect
    editor = seed(folio_browser, [paragraph('Preserved content')])
    script = '''(node, modifiers) => {
      const event = new KeyboardEvent('keydown', {key: 'h', bubbles: true, cancelable: true, ...modifiers});
      node.dispatchEvent(event); return event.defaultPrevented;
    }'''
    assert not page.get_by_role('textbox', name='Document title').evaluate(script, {'ctrlKey': True})
    assert not editor.evaluate(script, {'metaKey': True})
    expect(page.locator('#folioSidebar')).to_be_hidden()
    page.get_by_role('tab', name='Insert', exact=True).click()
    page.get_by_role('button', name='Insert link', exact=True).click()
    dialog = page.get_by_role('dialog', name='Insert a link', exact=True)
    expect(dialog).to_be_visible()
    assert not dialog.get_by_role('textbox').first.evaluate(script, {'ctrlKey': True})
    expect(page.locator('#folioSidebar')).to_be_hidden()
    expect(editor).to_have_text('Preserved content')


def test_replace_retargets_new_selection_without_resetting_existing_pane(folio_browser):
    page, expect = folio_browser.page, folio_browser.expect
    editor = seed(folio_browser, [paragraph('Same'), paragraph('Same'), paragraph('Same')])
    select_contents(editor.locator('p').last)
    expect(page.locator('#folioWordCount')).to_have_text('1 of 3 words')
    editor.press('Control+h')
    page.get_by_role('textbox', name='Replace with').fill('Changed')
    page.get_by_role('button', name='Replace current', exact=True).click()
    expect(editor.locator('p')).to_have_text(['Same', 'Same', 'Changed'])
    page.get_by_role('button', name='Quick undo', exact=True).click()
    expect(editor.locator('p')).to_have_text(['Same', 'Same', 'Same'])
    expect(editor).to_be_focused()
    select_contents(editor.locator('p').nth(1))
    editor.press('Control+h')
    expect(page.get_by_role('textbox', name='Replace with')).to_have_value('Changed')
    expect(page.locator('#folioSidebar [role=status]')).to_have_text('2 of 3 matches')
    page.get_by_role('button', name='Replace current', exact=True).click()
    expect(editor.locator('p')).to_have_text(['Same', 'Changed', 'Same'])


def test_completed_dialog_cannot_steal_focus_from_find_on_delayed_frame(folio_browser):
    browser = folio_browser
    page, expect = browser.page, browser.expect
    editor = seed(browser, [paragraph('Mosaik 🪶'), paragraph('Noch ein Mosaik 🪶')])
    revision = saved_document(browser)['revision']
    select_contents(editor.locator('p').first)
    expect(page.locator('#folioWordCount')).to_have_text('2 of 6 words')
    page.locator('#folioWordCount').click()
    details = page.get_by_role('dialog', name='Document statistics')
    expect(details).to_be_visible()
    # Model a busy browser that runs a dialog's animation-frame callback only
    # after the user has already opened Find. The callback must not steal focus.
    page.evaluate('''() => {
      window.folioTestRAF = window.requestAnimationFrame;
      window.folioTestFrames = [];
      window.requestAnimationFrame = callback => { window.folioTestFrames.push(callback); return 0; };
    }''')
    details.get_by_role('button', name='Done').evaluate('button => button.click()')
    expect(page.locator('dialog.folio-dialog')).to_have_count(0)
    editor.press('ControlOrMeta+f')
    find = page.get_by_role('searchbox', name='Find text')
    expect(find).to_be_focused()
    expect(find).to_have_value('Mosaik 🪶')
    page.evaluate('''() => {
      const callbacks = window.folioTestFrames;
      window.requestAnimationFrame = window.folioTestRAF;
      delete window.folioTestFrames; delete window.folioTestRAF;
      callbacks.forEach(callback => callback(performance.now()));
    }''')
    expect(find).to_be_focused()
    page.keyboard.insert_text('Mosaik')
    expect(find).to_have_value('Mosaik')
    expect(editor.locator('p')).to_have_text(['Mosaik 🪶', 'Noch ein Mosaik 🪶'])
    assert saved_document(browser)['revision'] == revision


def test_delayed_dialog_close_respects_new_find_focus(folio_browser):
    browser = folio_browser
    page, expect = browser.page, browser.expect
    editor = seed(browser, [paragraph('Mosaik 🪶'), paragraph('Noch ein Mosaik 🪶')])
    revision = saved_document(browser)['revision']
    select_contents(editor.locator('p').first)
    expect(page.locator('#folioWordCount')).to_have_text('2 of 6 words')
    page.locator('#folioWordCount').click()
    details = page.get_by_role('dialog', name='Document statistics')
    details.evaluate('''dialog => {
      dialog.addEventListener('close', event => {
        event.stopImmediatePropagation();
        dialog.dataset.heldClose = 'true';
        window.folioTestClose = () => dialog.dispatchEvent(new Event('close'));
      }, {capture: true, once: true});
    }''')
    details.get_by_role('button', name='Done').evaluate('button => button.click()')
    expect(page.locator('dialog.folio-dialog')).to_have_attribute('data-held-close', 'true')
    editor.press('ControlOrMeta+f')
    find = page.get_by_role('searchbox', name='Find text')
    expect(find).to_be_focused()
    page.evaluate('''() => { window.folioTestClose(); delete window.folioTestClose; }''')
    expect(page.locator('dialog.folio-dialog')).to_have_count(0)
    expect(find).to_be_focused()
    page.keyboard.insert_text('Mosaik')
    expect(find).to_have_value('Mosaik')
    expect(editor.locator('p')).to_have_text(['Mosaik 🪶', 'Noch ein Mosaik 🪶'])
    assert saved_document(browser)['revision'] == revision


def test_completed_dialog_returns_focus_and_selection_to_editor(folio_browser):
    page, expect = folio_browser.page, folio_browser.expect
    editor = seed(folio_browser, [paragraph('Selected words'), paragraph('Keep this paragraph')])
    select_contents(editor.locator('p').first)
    expect(page.locator('#folioWordCount')).to_have_text('2 of 5 words')
    page.locator('#folioWordCount').click()
    page.get_by_role('dialog', name='Document statistics').get_by_role('button', name='Done').click()
    expect(page.locator('dialog.folio-dialog')).to_have_count(0)
    expect(editor).to_be_focused()
    page.keyboard.press('ControlOrMeta+b')
    expect(editor.locator('p').first.locator('strong')).to_have_text('Selected words')
    expect(editor.locator('p').last.locator('strong')).to_have_count(0)
