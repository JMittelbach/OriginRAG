"""Find/replace must target the reviewed occurrence and preserve its rich text."""

import pytest

from test_folio_browser import folio_browser as folio_browser, saved_document
from test_folio_document_tools_browser import paragraph, seed
from test_folio_http import folio_server as folio_server


@pytest.mark.parametrize('option', ['Match case', 'Whole words'])
def test_replace_current_keeps_selected_occurrence_after_search_option_change(folio_browser, option):
    page, expect = folio_browser.page, folio_browser.expect
    editor = seed(folio_browser, [paragraph('Same'), paragraph('Same'), paragraph('Same')])
    editor.locator('p').nth(1).dblclick(position={'x': 10, 'y': 10})
    expect(page.locator('#folioWordCount')).to_have_text('1 of 3 words')
    editor.press('Control+h')
    expect(page.locator('#folioSidebar [role=status]')).to_have_text('2 of 3 matches')
    page.get_by_role('textbox', name='Replace with').fill('Changed')
    page.get_by_label(option, exact=True).check()
    expect(page.locator('#folioSidebar [role=status]')).to_have_text('2 of 3 matches')
    page.get_by_role('button', name='Replace current', exact=True).click()
    expect(editor.locator('p')).to_have_text(['Same', 'Changed', 'Same'])
    page.get_by_role('button', name='Quick undo', exact=True).click()
    expect(editor.locator('p')).to_have_text(['Same', 'Same', 'Same'])
    expect(editor).to_be_focused()
    # Undo restores the reviewed selection; replacing again must not jump to row one.
    page.get_by_role('button', name='Replace current', exact=True).click()
    expect(editor.locator('p')).to_have_text(['Same', 'Changed', 'Same'])


@pytest.mark.parametrize('command', ['Replace current', 'Replace all'])
def test_replacement_uses_match_formatting_not_unrelated_pending_typing_marks(folio_browser, command):
    browser = folio_browser
    page, expect = browser.page, browser.expect
    editor = seed(browser, [
        {'type': 'paragraph', 'content': [{'type': 'text', 'text': 'cat', 'marks': [
            {'type': 'italic'}, {'type': 'link', 'attrs': {'href': 'https://example.org/preserved'}}]}]},
        paragraph('cat'), paragraph('Caret'),
    ])
    before = editor.evaluate('node => node.editor.getJSON()')
    editor.locator('p').last.click()
    editor.press('End')
    page.get_by_role('button', name='Bold', exact=True).click()
    expect(page.get_by_role('button', name='Bold', exact=True)).to_have_attribute('aria-pressed', 'true')
    expect(editor).to_be_focused()
    assert editor.evaluate("node => node.editor.state.storedMarks.some(mark => mark.type.name === 'bold')")
    page.get_by_role('button', name='Find and replace', exact=True).click()
    page.get_by_role('searchbox', name='Find text').fill('cat')
    page.get_by_role('textbox', name='Replace with').fill('dog')
    page.get_by_role('button', name=command, exact=True).click()
    expect(editor.locator('p').first.locator('em')).to_have_text('dog')
    expect(editor.locator('p').first.locator('a')).to_have_attribute('href', 'https://example.org/preserved')
    expect(editor.locator('strong')).to_have_count(0)
    expect(editor.locator('p')).to_have_text(['dog', 'dog' if command == 'Replace all' else 'cat', 'Caret'])
    page.get_by_role('button', name='Quick undo', exact=True).click()
    expect(editor.locator('p')).to_have_text(['cat', 'cat', 'Caret'])
    assert editor.evaluate('node => node.editor.getJSON()') == before
    expect(page.locator('#folioSaveStatus')).to_have_text('Saved')
    page.reload()
    expect(editor.locator('p')).to_have_text(['cat', 'cat', 'Caret'])
    assert editor.evaluate('node => node.editor.getJSON()') == before


@pytest.mark.parametrize(('query', 'replacement'), [
    ('a+b', r'[$&]\1'), ('[x]', '🪶 $1'), ('🪶', 'e\u0301'), ('e\u0301', 'café'), ('(a|b).?', ''),
])
def test_find_treats_metacharacters_and_unicode_literally_with_atomic_undo(folio_browser, query, replacement):
    browser = folio_browser
    page, expect = browser.page, browser.expect
    original = [f'Before {query} after', f'Another {query} here']
    editor = seed(browser, [paragraph(text) for text in original])
    page.get_by_role('button', name='Find and replace', exact=True).click()
    find = page.get_by_role('searchbox', name='Find text')
    find.fill(query)
    expect(editor.locator('.folio-search-hit')).to_have_count(2)
    page.get_by_role('textbox', name='Replace with').fill(replacement)
    page.get_by_role('button', name='Replace all', exact=True).click()
    expect(editor.locator('p')).to_have_text([text.replace(query, replacement) for text in original])
    page.get_by_role('button', name='Quick undo', exact=True).click()
    expect(editor.locator('p')).to_have_text(original)
    expect(page.locator('#folioSaveStatus')).to_have_text('Saved')
    revision = saved_document(browser)['revision']
    find.fill('absent literal [query].*')
    find.press('Enter')
    expect(page.locator('#folioSidebar [role=status]')).to_have_text('No matches')
    for name in ['Replace current', 'Replace all']:
        page.get_by_role('button', name=name, exact=True).click()
        expect(editor.locator('p')).to_have_text(original)
    assert saved_document(browser)['revision'] == revision
