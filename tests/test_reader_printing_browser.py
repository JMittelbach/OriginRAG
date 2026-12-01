import hashlib
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import fitz
import pytest

import test_web_chat as helpers
from test_web_reader import reader_server as reader_server


@pytest.mark.parametrize('reader_server', [{'pages': 4}, {'pages': 4, 'auth': True}], indirect=True)
@pytest.mark.parametrize('browser_name', ['chromium', 'firefox'])
def test_print_opens_original_pdf_and_preserves_reader(reader_server, browser_name):
    pw = pytest.importorskip('playwright.sync_api')
    port, fingerprint, tmp, auth = reader_server
    base = f'http://127.0.0.1:{port}'
    with pw.sync_playwright() as engine:
        launch_options = {'firefox_user_prefs': {'pdfjs.disabled': False}} if browser_name == 'firefox' else {}
        browser = getattr(engine, browser_name).launch(**launch_options)
        context = browser.new_context()
        if auth:
            headers = helpers.login_headers(port, 'alice', 'quiet-lantern-river-orbit-47')[0]
            context.add_cookies([{'name': c.split('=', 1)[0], 'value': c.split('=', 1)[1], 'url': base}
                                for c in headers['Cookie'].split('; ')])
        page = context.new_page()
        errors, writes = [], []
        page.on('pageerror', lambda e: errors.append(str(e)))
        page.on('request', lambda r: writes.append(r.url) if r.method == 'POST' else None)
        page.add_init_script('''window.printCalls = 0; window.printBlobs = 0;
          window.print = () => { window.printCalls++; };
          const toBlob = HTMLCanvasElement.prototype.toBlob;
          HTMLCanvasElement.prototype.toBlob = function(...args) {
            window.printBlobs++; return toBlob.apply(this, args);
          };''')
        page.goto(base + '/reader?paper_id=P1')
        pw.expect(page.locator('#fit')).to_be_enabled(timeout=20000)
        page.locator('#textLayer span').first.evaluate('''el => {
          const range = document.createRange(); range.selectNodeContents(el);
          const selection = getSelection(); selection.removeAllRanges(); selection.addRange(range);
        }''')
        page.locator('#highlight').click()
        page.locator('.note textarea').fill('An unsaved private note.')
        rendered_before = page.locator('.page-canvas').count()
        page_number = page.locator('#pageNumber').input_value()
        writes.clear()
        link = page.get_by_role('link', name='Print paper', exact=True)
        pw.expect(link).to_have_attribute('target', '_blank')
        pw.expect(link).to_have_attribute('rel', 'noopener noreferrer')
        with context.expect_event('response', predicate=lambda r: '/api/library/pdf?' in r.url) as received:
            with page.expect_popup() as opened:
                link.click()
        popup = opened.value
        response = received.value
        assert response.status in (200, 206)
        assert response.headers['content-type'] == 'application/pdf'
        assert response.headers['content-disposition'].startswith('inline;')
        assert parse_qs(urlparse(response.url).query) == {'paper_id': ['P1']}
        assert popup != page
        assert popup.evaluate('window.opener === null')
        original = context.request.get(base + '/api/library/pdf?paper_id=P1')
        assert original.ok
        assert hashlib.sha256(original.body()).hexdigest() == fingerprint
        with fitz.open(stream=original.body(), filetype='pdf') as pdf:
            assert len(pdf) == 4
            assert pdf[3].rect.width > pdf[3].rect.height
            assert 'An unsaved private note.' not in ''.join(p.get_text() for p in pdf)
        popup.close()
        page.bring_to_front()
        pw.expect(page.locator('.note textarea')).to_have_value('An unsaved private note.')
        pw.expect(page.locator('#pageNumber')).to_have_value(page_number)
        assert page.locator('.page-canvas').count() == rendered_before
        assert page.locator('#readerPrintPages, #printDialog').count() == 0
        assert page.evaluate('window.printCalls') == 0
        assert page.evaluate('window.printBlobs') == 0
        pw.expect(page.locator('#globalNavigation')).to_be_visible()
        with page.expect_popup() as reopened:
            page.keyboard.press('Control+p')
        reopened.value.close()
        assert page.evaluate('window.printCalls') == 0
        assert not writes and not errors
        if auth:
            anonymous = browser.new_context()
            assert anonymous.request.get(base + '/api/library/pdf?paper_id=P1').status == 401
            anonymous.close()
        browser.close()


def test_print_with_browser_configured_to_download_pdfs(reader_server):
    pw = pytest.importorskip('playwright.sync_api')
    port, fingerprint, _, _ = reader_server
    with pw.sync_playwright() as engine:
        browser = engine.firefox.launch(firefox_user_prefs={'pdfjs.disabled': True})
        context = browser.new_context(accept_downloads=True)
        page = context.new_page()
        page.goto(f'http://127.0.0.1:{port}/reader?paper_id=P1')
        pw.expect(page.locator('#fit')).to_be_enabled(timeout=20000)
        with page.expect_download() as downloaded:
            page.get_by_role('link', name='Print paper').click()
        assert hashlib.sha256(Path(downloaded.value.path()).read_bytes()).hexdigest() == fingerprint
        pw.expect(page.locator('#fit')).to_be_enabled()
        pw.expect(page.locator('#globalNavigation')).to_be_visible()
        browser.close()


@pytest.fixture
def print_fixture(reader_server):
    pw = pytest.importorskip('playwright.sync_api')
    base = f'http://127.0.0.1:{reader_server[0]}'
    with pw.sync_playwright() as engine:
        browser = engine.chromium.launch()
        page = browser.new_page()
        errors = []
        page.on('pageerror', lambda e: errors.append(str(e)))
        page.route('**/print-fixture?*', lambda route: route.fulfill(content_type='text/html', body='''
          <button id="printPDF" disabled aria-label="Print paper">Print</button>
          <output id="status"></output><dialog id="anotherDialog">Another dialog</dialog>'''))
        page.goto(base + '/print-fixture?paper_id=P1')
        page.evaluate('''async () => {
          const {paperPrinting} = await import('/assets/reader/printing.mjs');
          window.printCalls = 0; window.clicks = 0;
          window.print = () => {window.printCalls++};
          window.printing = paperPrinting({status:(text,error)=>{
            document.getElementById('status').textContent=text;
            document.getElementById('status').dataset.error=String(Boolean(error));
          }});
          document.getElementById('printPDF').addEventListener('click', event => {
            window.clicks++; event.preventDefault();
          });
        }''')
        yield page, pw.expect
        assert not errors
        browser.close()


def test_print_handoff_works_with_legacy_button_before_pdf_load(print_fixture):
    page, expect = print_fixture
    link = page.get_by_role('link', name='Print paper')
    expect(link).to_be_visible()
    expect(link).to_have_attribute('href', '/api/library/pdf?paper_id=P1')
    assert link.get_attribute('disabled') is None
    link.click()
    expect(page.locator('#status')).to_contain_text('In the PDF tab')
    assert page.evaluate('window.clicks') == 1
    assert page.evaluate('window.printCalls') == 0
    assert page.locator('canvas, img, #readerPrintPages, #printDialog').count() == 0


def test_print_shortcuts_respect_repeat_composition_modifiers_and_dialogs(print_fixture):
    page, _ = print_fixture
    for extra in ({'repeat': True}, {'isComposing': True}, {'shiftKey': True}, {'altKey': True}):
        page.evaluate('extra => document.dispatchEvent(new KeyboardEvent("keydown", '
                      '{key:"p", ctrlKey:true, bubbles:true, cancelable:true, ...extra}))', extra)
    assert page.evaluate('window.clicks') == 0
    page.evaluate('document.getElementById("anotherDialog").showModal()')
    page.keyboard.press('Control+p')
    assert page.evaluate('window.clicks') == 0
    page.evaluate('document.getElementById("anotherDialog").close()')
    page.keyboard.press('Control+p')
    page.keyboard.press('Meta+p')
    assert page.evaluate('window.clicks') == 2
    assert page.evaluate('window.printCalls') == 0


@pytest.mark.parametrize('paper_id', ['', 'x' * 161, 'P & /?ü#'])
def test_print_url_validation_and_encoding(reader_server, paper_id):
    pw = pytest.importorskip('playwright.sync_api')
    base = f'http://127.0.0.1:{reader_server[0]}'
    with pw.sync_playwright() as engine:
        browser = engine.chromium.launch()
        page = browser.new_page()
        page.route('**/print-fixture', lambda route: route.fulfill(content_type='text/html',
                   body='<a id="printPDF">Print</a><output id="status"></output>'))
        page.goto(base + '/print-fixture')
        result = page.evaluate('''async paperId => {
          history.replaceState(null, '', '/print-fixture?' + new URLSearchParams({paper_id:paperId}));
          const {paperPrinting} = await import('/assets/reader/printing.mjs');
          paperPrinting({status:text => document.getElementById('status').textContent=text});
          const link=document.getElementById('printPDF');
          return {hidden:link.hidden,href:link.getAttribute('href')};
        }''', paper_id)
        if paper_id and len(paper_id) <= 160:
            assert not result['hidden']
            assert parse_qs(urlparse(result['href']).query) == {'paper_id': [paper_id]}
            assert result['href'].startswith('/api/library/pdf?')
        else:
            assert result['hidden'] and result['href'] is None
            page.keyboard.press('Control+p')
            pw.expect(page.locator('#status')).to_have_text('Open a paper first to print its PDF.')
        browser.close()
