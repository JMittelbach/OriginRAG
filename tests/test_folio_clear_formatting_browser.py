import pytest

from test_folio_browser import folio_browser as folio_browser, saved_document
from test_folio_document_tools_browser import paragraph, seed
from test_folio_http import folio_server as folio_server


def test_clear_formatting_preserves_links_content_and_paragraph_layout(folio_browser):
    b = folio_browser
    editor = seed(b, [{'type': 'heading', 'attrs': {'level': 2, 'indentLeft': 18}, 'content': [
        {'type': 'text', 'text': 'A source', 'marks': [
            {'type': 'bold'}, {'type': 'italic'},
            {'type': 'textStyle', 'attrs': {'fontSize': '22pt', 'color': '#ff0000'}},
            {'type': 'highlight', 'attrs': {'color': '#ffff00'}},
            {'type': 'link', 'attrs': {'href': 'https://example.org/paper'}}]},
    ]}, paragraph('Leave this alone')])
    editor.evaluate('node => node.editor.commands.setTextSelection({from: 1, to: 9})')
    before = editor.evaluate('node => node.editor.getJSON()')
    b.page.get_by_role('button', name='Clear formatting', exact=True).click()
    after = editor.evaluate('node => node.editor.getJSON()')
    assert after['content'][0]['type'] == 'heading'
    assert after['content'][0]['attrs'] == before['content'][0]['attrs']
    assert after['content'][1] == before['content'][1]
    assert after['content'][0]['content'][0]['text'] == 'A source'
    assert [m['type'] for m in after['content'][0]['content'][0]['marks']] == ['link']
    b.expect(editor.locator('a')).to_have_attribute('href', 'https://example.org/paper')
    b.page.get_by_role('button', name='Quick undo', exact=True).click()
    assert editor.evaluate('node => node.editor.getJSON()') == before
    b.page.get_by_role('button', name='Quick redo', exact=True).click()
    assert editor.evaluate('node => node.editor.getJSON()') == after
    b.expect(b.page.locator('#folioSaveStatus')).to_have_text('Saved')
    b.page.reload()
    b.expect(editor.locator('a')).to_have_text('A source')


def test_clear_at_caret_changes_future_typing_not_existing_text(folio_browser):
    b = folio_browser
    editor = seed(b, [{'type': 'paragraph', 'content': [
        {'type': 'text', 'text': 'Bold', 'marks': [{'type': 'bold'}]}]}])
    editor.evaluate('node => node.editor.chain().focus().setTextSelection(3).run()')
    before = editor.evaluate('node => node.editor.getJSON()')
    b.page.get_by_role('button', name='Clear formatting', exact=True).click()
    assert editor.evaluate('node => node.editor.getJSON()') == before
    editor.press('x')
    b.expect(editor).to_have_text('Boxld')
    content = editor.evaluate('node => node.editor.getJSON().content[0].content')
    assert content[1] == {'type': 'text', 'text': 'x'}
    assert content[0]['marks'] == content[2]['marks'] == [{'type': 'bold'}]


def test_clear_plain_text_does_not_save_a_revision(folio_browser):
    b = folio_browser
    editor = seed(b, [paragraph('Plain text')])
    editor.press('ControlOrMeta+a')
    revision = saved_document(b)['revision']
    b.page.get_by_role('button', name='Clear formatting', exact=True).click()
    assert saved_document(b)['revision'] == revision



@pytest.mark.parametrize('mode,expected', [
    ('upper', 'HELLO WORLD. ANOTHER SENTENCE!'),
    ('lower', 'hello world. another sentence!'),
    ('words', 'Hello World. Another Sentence!'),
    ('sentence', 'Hello world. Another sentence!'),
    ('toggle', 'hEllO wORLD. aNOTHER sENTENCE!'),
])
def test_word_change_case_preserves_inline_marks_and_undo(folio_browser, mode, expected):
    b = folio_browser
    editor = seed(b, [{'type': 'paragraph', 'content': [
        {'type': 'text', 'text': 'He', 'marks': [{'type': 'bold'}]},
        {'type': 'text', 'text': 'LLo World. '},
        {'type': 'text', 'text': 'Another Sentence!', 'marks': [
            {'type': 'link', 'attrs': {'href': 'https://example.org/source'}}, {'type': 'italic'}]},
    ]}])
    editor.press('ControlOrMeta+a')
    before = editor.evaluate('node => node.editor.getJSON()')
    b.page.get_by_label('Change case', exact=True).select_option(mode)
    b.expect(editor).to_have_text(expected)
    assert editor.evaluate('node => node.editor.state.selection.empty') is False
    b.expect(editor.locator('strong')).to_have_text(expected[:2])
    b.expect(editor.locator('a')).to_have_attribute('href', 'https://example.org/source')
    b.expect(editor.locator('a em, em a')).to_have_count(1)
    b.page.get_by_role('button', name='Quick undo', exact=True).click()
    assert editor.evaluate('node => node.editor.getJSON()') == before
    b.page.get_by_role('button', name='Quick redo', exact=True).click()
    b.expect(editor).to_have_text(expected)


def test_case_handles_unicode_growth_and_partial_selection(folio_browser):
    b = folio_browser
    editor = seed(b, [paragraph('Before straße 🪶 κόσμος after')])
    editor.evaluate('node => node.editor.commands.setTextSelection({from: 8, to: 24})')
    b.page.get_by_label('Change case', exact=True).select_option('upper')
    b.expect(editor).to_have_text('Before STRASSE 🪶 ΚΌΣΜΟΣ after')
    b.page.get_by_label('Change case', exact=True).select_option('lower')
    b.expect(editor).to_have_text('Before strasse 🪶 κόσμος after')
    b.page.get_by_role('button', name='Quick undo', exact=True).click()
    b.page.get_by_role('button', name='Quick undo', exact=True).click()
    b.expect(editor).to_have_text('Before straße 🪶 κόσμος after')


@pytest.mark.parametrize('action', ['clear', 'case'])
def test_format_actions_only_change_selected_table_column(folio_browser, action):
    b = folio_browser
    def cell(text):
        return {'type': 'tableCell', 'content': [{'type': 'paragraph', 'content': [
            {'type': 'text', 'text': text, 'marks': [{'type': 'bold'}, {'type': 'link', 'attrs': {'href': '#anchor'}}]}]}]}
    editor = seed(b, [{'type': 'table', 'content': [
        {'type': 'tableRow', 'content': [cell('Left one'), cell('Right one')]},
        {'type': 'tableRow', 'content': [cell('Left two'), cell('Right two')]},
    ]}])
    editor.locator('td').nth(1).locator('p').click()
    b.page.get_by_role('tab', name='Table', exact=True).click()
    b.page.get_by_role('button', name='Select column', exact=True).click()
    b.page.get_by_role('tab', name='Home', exact=True).click()
    if action == 'clear':
        b.page.get_by_role('button', name='Clear formatting', exact=True).click()
        for index in (1, 3):
            b.expect(editor.locator('td').nth(index).locator('strong')).to_have_count(0)
        b.expect(editor.locator('a')).to_have_count(4)
    else:
        b.page.get_by_label('Change case', exact=True).select_option('upper')
        b.expect(editor.locator('td')).to_have_text(['Left one', 'RIGHT ONE', 'Left two', 'RIGHT TWO'])
    for index in (0, 2):
        b.expect(editor.locator('td').nth(index).locator('strong')).to_have_count(1)


def test_case_no_selection_and_unchanged_case_do_not_save(folio_browser):
    b = folio_browser
    editor = seed(b, [paragraph('UPPER')])
    revision = saved_document(b)['revision']
    b.page.get_by_label('Change case', exact=True).select_option('lower')
    b.expect(b.page.locator('#folioNotice')).to_contain_text('Select the text')
    editor.press('ControlOrMeta+a')
    b.page.get_by_label('Change case', exact=True).select_option('upper')
    assert saved_document(b)['revision'] == revision


def test_shift_f3_cycles_case_and_keeps_selection(folio_browser):
    b = folio_browser
    editor = seed(b, [paragraph('two words')])
    editor.press('ControlOrMeta+a')
    for expected in ('Two Words', 'TWO WORDS', 'two words'):
        editor.press('Shift+F3')
        b.expect(editor).to_have_text(expected)
        assert not editor.evaluate('n => n.editor.state.selection.empty')
    b.page.get_by_role('button', name='Quick undo', exact=True).click()
    b.expect(editor).to_have_text('TWO WORDS')


def test_case_preserves_notes_and_hard_breaks(folio_browser):
    b = folio_browser
    editor = seed(b, [{'type': 'paragraph', 'content': [
        {'type': 'text', 'text': 'first.'}, {'type': 'hardBreak'},
        {'type': 'text', 'text': 'second'},
        {'type': 'footnote', 'attrs': {'id': 'b' * 32, 'kind': 'footnote', 'text': 'Keep note unchanged.'}},
    ]}])
    editor.press('ControlOrMeta+a')
    b.page.get_by_label('Change case', exact=True).select_option('sentence')
    content = editor.evaluate('n => n.editor.getJSON().content[0].content')
    assert content[0]['text'] == 'First.' and content[2]['text'] == 'Second'
    assert content[1]['type'] == 'hardBreak'
    assert content[3]['attrs']['text'] == 'Keep note unchanged.'


@pytest.mark.parametrize('width', [1500, 390])
def test_case_control_stays_compact_and_usable(folio_browser, width):
    b = folio_browser
    editor = seed(b, [paragraph('A compact writing toolbar')])
    b.page.set_viewport_size({'width': width, 'height': 950})
    editor.press('ControlOrMeta+a')
    control = b.page.get_by_label('Change case', exact=True)
    control.scroll_into_view_if_needed()
    assert control.bounding_box()['width'] <= 60
    control.select_option('upper')
    b.expect(editor).to_have_text('A COMPACT WRITING TOOLBAR')
    b.expect(b.page.locator('#folioSaveStatus')).to_have_text('Saved')
    b.expect(b.page.locator('#folioWordCount')).to_contain_text('4 words')
    b.page.screenshot(path=str(b.tmp / f'case-toolbar-{width}.png'))
