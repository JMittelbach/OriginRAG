import pytest

from test_folio_browser import folio_browser as folio_browser, saved_document
from test_folio_document_tools_browser import paragraph, seed
from test_folio_http import folio_server as folio_server


@pytest.mark.parametrize('width', [390, 1500, 2282])
def test_home_ribbon_layout_matches_reference_groups(folio_browser, width):
    b = folio_browser
    b.page.set_viewport_size({'width': width, 'height': 1000})
    seed(b, [paragraph('A more familiar writing space')])
    b.page.evaluate("document.documentElement.dataset.theme = 'dark'")
    ribbon = b.page.locator('#folioRibbon')
    assert ribbon.locator('.folio-ribbon-group').evaluate_all('(nodes) => nodes.map(n => n.dataset.group)') == [
        'clipboard', 'font', 'paragraph', 'styles', 'style-tools', 'editing']
    assert ribbon.bounding_box()['height'] <= 104
    b.expect(b.page.locator('#folioCanvas')).to_have_css('background-color', 'rgb(25, 25, 25)')
    assert b.page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    gallery = ribbon.locator('.folio-style-gallery')
    assert gallery.locator('button').count() == 13
    if gallery.evaluate('n => n.scrollWidth > n.clientWidth'):
        b.page.get_by_role('button', name='Next styles', exact=True).click()
        b.page.wait_for_function("() => document.querySelector('.folio-style-gallery').scrollLeft > 0")
    b.page.get_by_role('button', name='All styles', exact=True).click()
    pane = b.page.locator('#folioSidebar')
    b.expect(pane.get_by_role('heading', name='Styles', exact=True)).to_be_visible()
    b.expect(pane.get_by_role('button', name='Heading 6', exact=True)).to_be_visible()
    pane.get_by_role('button', name='Close sidebar', exact=True).click()
    b.expect(pane).to_be_hidden()
    ribbon.evaluate('node => node.scrollLeft = 0')
    gallery.evaluate("node => node.scrollTo({left: 0, behavior: 'instant'})")
    b.page.locator('#folioCanvas').evaluate('node => node.scrollTop = 0')
    b.page.mouse.move(10, 400)
    b.page.screenshot(path=str(b.tmp / f'folio-home-reference-{width}.png'))


@pytest.mark.parametrize('style,attribute,expected', [
    ('Title', 'fontSize', '28pt'), ('Subtitle', 'fontSize', '16pt'),
    ('Quote', 'indentLeft', 36), ('No Spacing', 'lineHeight', '1'),
])
def test_style_pane_applies_real_formatting_preserving_links_and_undo(folio_browser, style, attribute, expected):
    b = folio_browser
    editor = seed(b, [{'type': 'paragraph', 'content': [
        {'type': 'text', 'text': 'A linked finding', 'marks': [{'type': 'link', 'attrs': {'href': 'https://example.org/source'}}]},
    ]}, paragraph('Unchanged paragraph')])
    editor.evaluate('n => n.editor.commands.setTextSelection({from: 1, to: 17})')
    before = editor.evaluate('n => n.editor.getJSON()')
    b.page.get_by_role('button', name='Styles pane', exact=True).click()
    b.page.locator('#folioSidebar').get_by_role('button', name=style, exact=True).click()
    after = editor.evaluate('n => n.editor.getJSON()')
    node = after['content'][0]
    if attribute == 'fontSize':
        assert next(m for m in node['content'][0]['marks'] if m['type'] == 'textStyle')['attrs'][attribute] == expected
    else:
        assert node['attrs'][attribute] == expected
    assert after['content'][1] == before['content'][1]
    b.expect(editor.locator('a')).to_have_attribute('href', 'https://example.org/source')
    b.page.get_by_role('button', name='Quick undo', exact=True).click()
    assert editor.evaluate('n => n.editor.getJSON()') == before
    b.page.get_by_role('button', name='Quick redo', exact=True).click()
    b.expect(b.page.locator('#folioSaveStatus')).to_have_text('Saved')
    assert editor.evaluate('(n, content) => n.editor.schema.nodeFromJSON(content).toJSON()', saved_document(b)['content']) == after
    b.page.reload()
    assert editor.evaluate('n => n.editor.getJSON()') == after


def test_ribbon_paste_preserves_rich_text_and_selection(folio_browser):
    b = folio_browser
    editor = seed(b, [paragraph('Before replace after')])
    editor.evaluate('n => n.editor.commands.setTextSelection({from: 8, to: 15})')
    b.page.evaluate('''() => Object.defineProperty(navigator, 'clipboard', {configurable: true, value: {
        read: async () => [{types: ['text/html', 'text/plain'], getType: async () =>
          new Blob(['<strong>rich</strong> <a href="https://example.org/paper">source</a>'], {type: 'text/html'})}]
    }})''')
    b.page.get_by_role('button', name='Paste', exact=True).click()
    b.expect(editor).to_have_text('Before rich source after')
    b.expect(editor.locator('strong')).to_have_text('rich')
    b.expect(editor.locator('a')).to_have_attribute('href', 'https://example.org/paper')
    b.page.get_by_role('button', name='Quick undo', exact=True).click()
    b.expect(editor).to_have_text('Before replace after')


def test_blocked_clipboard_keeps_document_and_offers_keyboard_paste(folio_browser):
    b = folio_browser
    editor = seed(b, [paragraph('Keep this text')])
    b.expect(b.page.get_by_role('button', name='Cut', exact=True)).to_be_disabled()
    b.page.evaluate('''() => Object.defineProperty(navigator, 'clipboard', {configurable: true, value: {
        read: async () => {throw new DOMException('denied', 'NotAllowedError')}
    }})''')
    b.page.get_by_role('button', name='Paste', exact=True).click()
    b.expect(b.page.locator('#folioNotice')).to_contain_text('to paste')
    b.expect(editor).to_have_text('Keep this text')
    editor.press('ControlOrMeta+a')
    b.expect(b.page.get_by_role('button', name='Cut', exact=True)).to_be_enabled()
    b.page.evaluate("document.execCommand = () => false")
    b.page.get_by_role('button', name='Cut', exact=True).click()
    b.expect(editor).to_have_text('Keep this text')
    b.expect(b.page.locator('#folioNotice')).to_contain_text('to cut the selection')


def test_delayed_paste_never_overwrites_intervening_edits(folio_browser):
    b = folio_browser
    editor = seed(b, [paragraph('Original text')])
    editor.press('ControlOrMeta+a')
    b.page.evaluate('''() => Object.defineProperty(navigator, 'clipboard', {configurable: true, value: {
        read: () => new Promise(resolve => {window.finishPaste = () => resolve([
            {types: ['text/plain'], getType: async () => new Blob(['Old clipboard'])}])})
    }})''')
    b.page.get_by_role('button', name='Paste', exact=True).click()
    editor.fill('A newer edit')
    b.page.evaluate('finishPaste()')
    b.expect(b.page.locator('#folioNotice')).to_contain_text('document changed')
    b.expect(editor).to_have_text('A newer edit')


@pytest.mark.parametrize('action', ['Copy', 'Cut'])
def test_clipboard_buttons_use_editor_rich_selection_without_touching_system_clipboard(folio_browser, action):
    b = folio_browser
    editor = seed(b, [{'type': 'paragraph', 'content': [
        {'type': 'text', 'text': 'A bold selection', 'marks': [{'type': 'bold'}]},
    ]}])
    editor.press('ControlOrMeta+a')
    b.page.evaluate('''() => {document.execCommand = action => {
        const data = new DataTransfer();
        const event = new ClipboardEvent(action, {clipboardData: data, bubbles: true, cancelable: true});
        document.querySelector('#folioEditor .tiptap').dispatchEvent(event);
        window.copied = {text: event.clipboardData.getData('text/plain'), html: event.clipboardData.getData('text/html')};
        return event.defaultPrevented;
    }}''')
    b.page.get_by_role('button', name=action, exact=True).click()
    copied = b.page.evaluate('copied')
    assert copied['text'] == 'A bold selection'
    assert '<strong>' in copied['html']
    b.expect(editor).to_have_text('' if action == 'Cut' else 'A bold selection')
    if action == 'Cut':
        b.page.get_by_role('button', name='Quick undo', exact=True).click()
        b.expect(editor.locator('strong')).to_have_text('A bold selection')


def test_style_presets_at_empty_caret_and_noop_do_not_create_revisions(folio_browser):
    b = folio_browser
    editor = seed(b, [{'type': 'paragraph'}])
    b.page.get_by_role('button', name='Title', exact=True).click()
    editor.press('H')
    b.expect(editor.locator('[style*="font-size: 28pt"]')).to_have_text('H')
    b.expect(b.page.locator('#folioSaveStatus')).to_have_text('Saved')
    before = saved_document(b)['revision']
    b.page.get_by_role('button', name='Title', exact=True).click()
    b.expect(b.page.get_by_role('button', name='Title', exact=True)).to_have_attribute('aria-pressed', 'true')
    b.expect(b.page.get_by_role('button', name='Normal', exact=True)).to_have_attribute('aria-pressed', 'false')
    assert saved_document(b)['revision'] == before


def test_rich_paste_rejects_scripts_and_remote_images(folio_browser):
    b = folio_browser
    editor = seed(b, [{'type': 'paragraph'}])
    b.page.evaluate('''() => Object.defineProperty(navigator, 'clipboard', {configurable: true, value: {
        read: async () => [{types: ['text/html'], getType: async () => new Blob([
            '<p>Safe <a href="javascript:alert(1)">text</a></p><script>window.unsafePaste = true</script>' +
            '<img src="https://example.org/private-tracker.png" onerror="window.unsafePaste = true">'
        ], {type: 'text/html'})}]
    }})''')
    b.page.get_by_role('button', name='Paste', exact=True).click()
    b.expect(editor).to_have_text('Safe text')
    b.expect(editor.locator('img, script, a[href^="javascript:"]')).to_have_count(0)
    assert b.page.evaluate('window.unsafePaste === undefined')
