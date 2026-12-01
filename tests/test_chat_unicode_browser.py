import pytest

pytest.importorskip('playwright.sync_api')
from playwright.sync_api import expect
from test_web_onboarding_browser import browser_page as browser_page


def test_persian_and_greek_input_is_sent_unchanged(browser_page):
    page, _, _, _ = browser_page
    page.locator('#guideSkip').click()
    question = 'لطفاً نقش TNF-β و Δ را در سلول‌های کبدی توضیح بده.'
    field = page.locator('#message')
    field.fill(question)
    expect(field).to_have_css('direction', 'rtl')
    with page.expect_request('**/api/chat') as sent:
        field.press('Enter')
    expect(page.locator('.user .bubble').last).to_have_text(question)
    assert sent.value.post_data_json['message'] == question
    expect(page.locator('.user .bubble').last).to_have_css('direction', 'rtl')


def test_mixed_language_markdown_keeps_paragraphs_links_and_code_direction(browser_page):
    page, _, _, _ = browser_page
    page.locator('#guideSkip').click()
    text = ('## Results\n\nاین **پژوهش** دربارهٔ β و Δ است.\n\n'
            '- بیان ژن تغییر کرد.\n\n'
            '[Source 2026](https://doi.org/10.1234/example)\n\n'
            '```python\nvalue = "β Δ"\n```\n\n'
            '<script>alert(1)</script>')
    page.evaluate("text => addMessage('assistant', text)", text)
    answer = page.locator('.assistant .bubble').last
    expect(answer.locator('h2')).to_have_css('direction', 'ltr')
    expect(answer.locator('p').first).to_have_css('direction', 'rtl')
    expect(answer.locator('strong')).to_have_text('پژوهش')
    expect(answer.locator('ul')).to_have_css('direction', 'rtl')
    expect(answer.locator('li')).to_have_css('direction', 'rtl')
    expect(answer.locator('a')).to_have_css('direction', 'ltr')
    expect(answer.locator('pre')).to_have_css('direction', 'ltr')
    expect(answer.locator('code')).to_contain_text('β Δ')
    assert not answer.locator('script').count()
    page.set_viewport_size({'width': 390, 'height': 844})
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth + 1')


def test_loose_persian_list_after_english_heading_uses_rtl_markers(browser_page):
    page, _, _, _ = browser_page
    page.locator('#guideSkip').click()
    page.evaluate("text => addMessage('assistant', text)",
                  '## Results\n\n1. این نتیجه اول است.\n\n2. این نتیجه دوم است.')
    answer = page.locator('.assistant .bubble').last
    expect(answer.locator('ol')).to_have_css('direction', 'rtl')
    expect(answer.locator('li').first).to_have_css('direction', 'rtl')
    expect(answer.locator('li p').first).to_have_css('direction', 'rtl')


def test_input_direction_switches_back_for_latin_and_greek(browser_page):
    page, _, _, _ = browser_page
    page.locator('#guideSkip').click()
    field = page.locator('#message')
    field.fill('این مقاله را بخوان.')
    expect(field).to_have_css('direction', 'rtl')
    field.fill('β and Δ expression in malaria')
    expect(field).to_have_css('direction', 'ltr')
