import threading

import pytest


def test_chart_group_opens_exact_filtered_library(tmp_path, monkeypatch):
    playwright = pytest.importorskip('playwright.sync_api')
    from test_web_chat import web_chat as web

    catalogue = tuple(dict(paper_id=key, title=title, author='Example', year='2026',
                           topic=topic, topic_label=label, topic_curated=topic.startswith('curated_'))
                      for key, title, topic, label in [
                          ('A', 'Receptor binding', 'curated_example', 'Curated biology'),
                          ('B', 'Domain structure', 'curated_example', 'Curated biology'),
                          ('C', 'Battery storage', 'topic_auto', 'Battery materials'),
                      ])
    monkeypatch.setattr(web, 'library_catalog', lambda **kwargs: catalogue)
    app = web.WebChatApp(web.WebChatSettings(backend='template'), tmp_path / 'sessions')
    server = web.create_server('127.0.0.1', 0, web.build_handler(app))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with playwright.sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_page(viewport={'width': 1400, 'height': 950})
            errors = []
            page.on('pageerror', lambda exc: errors.append(str(exc)))
            page.goto(f'http://127.0.0.1:{server.server_address[1]}/chat')
            page.locator('#guideSkip').click()
            page.locator('#libraryStatsButton').click()
            group = page.locator('#libraryStatsGroups button').filter(has_text='Curated biology')
            group.wait_for()
            assert group.locator('strong').inner_text() == '2'
            assert group.bounding_box()['height'] < 30
            assert page.locator('#libraryStatsDonutTotal').inner_text() == '3'
            group.focus()
            page.keyboard.press('Enter')
            page.locator('#libraryResultCount').filter(has_text='2 papers').wait_for()
            assert page.locator('#libraryScope').input_value() == 'topic:curated_example'
            assert page.locator('#libraryResults .library-paper').count() == 2
            assert 'Battery storage' not in page.locator('#libraryResults').inner_text()
            assert page.locator('#libraryStatsPopover').is_hidden()
            assert not errors
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)
