"""Independent Word-like editing checks across contextual controls and documents."""

import base64
import io
import os
from pathlib import Path
import xml.etree.ElementTree as ET
import zipfile

from test_folio_browser import folio_browser as folio_browser
from test_folio_http import folio_server as folio_server
from test_folio_document_tools_browser import WORD, download, paragraph, seed
from test_folio_docx_edges import png
from test_folio_editing_polish_browser import select_contents


def test_replace_shortcut_targets_selected_table_cell_and_preserves_structure(folio_browser):
    browser = folio_browser
    page, expect = browser.page, browser.expect
    editor = seed(browser, [
        {'type': 'table', 'content': [{'type': 'tableRow', 'content': [
            {'type': 'tableCell', 'content': [paragraph('café')]},
            {'type': 'tableCell', 'content': [paragraph('café')]},
        ]}]},
        paragraph('Outside café'),
    ])
    cells = editor.locator('td')
    select_contents(cells.nth(1).locator('p'))
    editor.press('Control+h')
    replacement = page.get_by_role('textbox', name='Replace with', exact=True)
    expect(replacement).to_be_focused()
    expect(page.get_by_role('searchbox', name='Find text', exact=True)).to_have_value('café')
    expect(page.locator('#folioSidebar [role=status]')).to_have_text('2 of 3 matches')
    replacement.fill('résumé 🪶')
    page.get_by_role('button', name='Replace current', exact=True).click()
    expect(cells).to_have_text(['café', 'résumé 🪶'])
    expect(editor.locator(':scope > p')).to_have_text('Outside café')
    page.get_by_role('button', name='Quick undo', exact=True).click()
    expect(cells).to_have_text(['café', 'café'])
    expect(editor).to_be_focused()
    select_contents(cells.nth(1).locator('p'))
    editor.press('Control+h')
    expect(replacement).to_have_value('résumé 🪶')
    page.get_by_role('button', name='Replace current', exact=True).click()
    expect(cells).to_have_text(['café', 'résumé 🪶'])
    expect(page.locator('#folioSaveStatus')).to_have_text('Saved')
    page.reload()
    expect(cells).to_have_text(['café', 'résumé 🪶'])
    with zipfile.ZipFile(io.BytesIO(download(browser, 'DOCX'))) as archive:
        document = ET.fromstring(archive.read('word/document.xml'))
    assert [node.text for node in document.findall('.//w:tbl//w:t', WORD)] == ['café', 'résumé 🪶']


def test_contextual_picture_ribbon_keyboard_retains_object_selection(folio_browser):
    browser = folio_browser
    page, expect = browser.page, browser.expect
    image = 'data:image/png;base64,' + base64.b64encode(png(4, 2)).decode()
    editor = seed(browser, [paragraph('Before picture'), {'type': 'image', 'attrs': {
        'src': image, 'width': 120, 'height': 60, 'alt': 'Reference picture'}}, paragraph('After picture')])
    picture = editor.locator('img')
    picture.click()
    editor.press('Alt+F10')
    expect(page.get_by_role('tab', name='Home', exact=True)).to_be_focused()
    page.keyboard.press('End')
    expect(page.get_by_role('tab', name='Picture', exact=True)).to_be_focused()
    page.keyboard.press('ArrowDown')
    expect(page.get_by_role('button', name='Format Picture', exact=True)).to_be_focused()
    page.keyboard.press('Enter')
    pane = page.locator('#folioSidebar')
    expect(pane.get_by_role('heading', name='Format Picture', exact=True)).to_be_visible()
    width = pane.get_by_label('Width (px)', exact=True)
    width.fill('160')
    width.press('Enter')
    expect(picture).to_have_attribute('width', '160')
    expect(picture).to_have_attribute('height', '80')
    pane.get_by_label('Alt text', exact=True).focus()
    page.keyboard.press('Escape')
    expect(pane).to_be_hidden()
    expect(editor).to_be_focused()
    assert editor.evaluate('node => node.editor.state.selection.node?.type.name') == 'image'
    editor.press('Alt+F10')
    page.keyboard.press('ArrowDown')
    page.keyboard.press('ArrowRight')
    expect(page.get_by_role('button', name='Picture size and description', exact=True)).to_be_focused()
    page.keyboard.press('Escape')
    expect(editor).to_be_focused()
    expect(picture).to_have_attribute('alt', 'Reference picture')
    expect(page.locator('#folioSaveStatus')).to_have_text('Saved')
    directory = Path(os.environ.get('ORIGINRAG_UI_REVIEW_DIR', str(browser.tmp)))
    page.screenshot(path=str(directory / 'folio-word-audit-picture-keyboard.png'), animations='disabled')
    page.reload()
    expect(picture).to_have_attribute('width', '160')
    expect(picture).to_have_attribute('height', '80')
    with zipfile.ZipFile(io.BytesIO(download(browser, 'DOCX'))) as archive:
        document = ET.fromstring(archive.read('word/document.xml'))
    drawing_namespace = '{http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing}'
    extent = document.find('.//' + drawing_namespace + 'extent')
    assert extent.attrib == {'cx': str(160 * 9525), 'cy': str(80 * 9525)}
    assert document.find('.//' + drawing_namespace + 'docPr').get('descr') == 'Reference picture'


def test_repeating_format_painter_keeps_link_and_heading_then_cancels(folio_browser):
    page, expect = folio_browser.page, folio_browser.expect
    editor = seed(folio_browser, [
        {'type': 'paragraph', 'content': [{'type': 'text', 'text': 'Source café', 'marks': [
            {'type': 'bold'}, {'type': 'textStyle', 'attrs': {'fontSize': '18pt'}}]}]},
        {'type': 'heading', 'attrs': {'level': 2}, 'content': [{'type': 'text', 'text': 'Heading 🪶'}]},
        {'type': 'paragraph', 'content': [{'type': 'text', 'text': 'Linked résumé', 'marks': [
            {'type': 'link', 'attrs': {'href': 'https://example.org/kept'}}]}]},
        paragraph('Untouched ending'),
    ])
    select_contents(editor.locator('p').first)
    painter = page.get_by_role('button', name='Format painter', exact=True)
    painter.dblclick()
    expect(painter).to_have_attribute('aria-pressed', 'true')
    for target in [editor.locator('h2'), editor.locator('p').nth(1)]:
        select_contents(target)
        editor.dispatch_event('pointerup', {'button': 0})
        expect(target.locator('strong')).to_have_count(1)
        expect(target.locator('[style*="font-size: 18pt"]')).to_have_count(1)
        expect(painter).to_have_attribute('aria-pressed', 'true')
    expect(editor.locator('h2')).to_have_text('Heading 🪶')
    expect(editor.locator('a')).to_have_attribute('href', 'https://example.org/kept')
    editor.press('Escape')
    expect(painter).to_have_attribute('aria-pressed', 'false')
    select_contents(editor.locator('p').last)
    editor.dispatch_event('pointerup', {'button': 0})
    expect(editor.locator('p').last.locator('strong')).to_have_count(0)
    page.get_by_role('button', name='Quick undo', exact=True).click()
    expect(editor.locator('p').nth(1).locator('strong')).to_have_count(0)
    expect(editor.locator('h2 strong')).to_have_text('Heading 🪶')
    expect(editor.locator('a')).to_have_attribute('href', 'https://example.org/kept')
