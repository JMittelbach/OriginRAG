"""Folio starts light without overwriting an explicit workspace theme."""

import json

import pytest

from test_folio_browser import create_document, folio_browser as folio_browser
from test_folio_http import folio_server as folio_server


def test_light_default_and_explicit_dark_preference_survive_reload(folio_browser):
    b = folio_browser
    b.page.emulate_media(color_scheme='dark')
    create_document(b)
    b.expect(b.page.locator('html')).to_have_attribute('data-theme', 'light')
    b.expect(b.page.locator('#folioRibbon')).to_have_css('background-color', 'rgb(250, 250, 250)')
    assert b.page.evaluate('localStorage.getItem("originrag.appearance.v1")') is None
    b.page.reload()
    b.expect(b.page.locator('html')).to_have_attribute('data-theme', 'light')
    b.page.locator('#appearanceButton').click()
    b.expect(b.page.locator('#appearanceMode')).to_have_value('light')
    b.page.locator('#appearanceMode').select_option('dark')
    b.expect(b.page.locator('html')).to_have_attribute('data-theme', 'dark')
    b.page.reload()
    b.expect(b.page.locator('html')).to_have_attribute('data-theme', 'dark')
    b.expect(b.page.locator('#folioRibbon')).to_have_css('background-color', 'rgb(41, 41, 41)')


@pytest.mark.parametrize('mode,expected', [('dark', 'dark'), ('black', 'black'), ('system', 'dark'), ('invalid', 'light')])
def test_saved_mode_takes_precedence_over_folio_default(folio_browser, mode, expected):
    b = folio_browser
    b.page.emulate_media(color_scheme='dark')
    value = json.dumps(json.dumps({'mode': mode, 'background': 'forest'}))
    b.page.add_init_script(f'localStorage.setItem("originrag.appearance.v1", {value});')
    create_document(b)
    b.expect(b.page.locator('html')).to_have_attribute('data-theme', expected)
    b.expect(b.page.locator('html')).to_have_attribute('data-background', 'forest')


def test_folio_default_does_not_change_other_workspaces(folio_browser):
    b = folio_browser
    b.page.goto(b.base + '/folio')
    b.expect(b.page.locator('html')).to_have_attribute('data-theme', 'light')
    b.page.goto(b.base + '/library')
    b.expect(b.page.locator('html')).to_have_attribute('data-theme', 'dark')
    b.page.goto(b.base + '/folio')
    b.expect(b.page.locator('html')).to_have_attribute('data-theme', 'light')


def test_light_default_when_browser_storage_unavailable(folio_browser):
    b = folio_browser
    b.page.add_init_script('''
      Storage.prototype.getItem = () => { throw new DOMException('Blocked', 'SecurityError'); };
    ''')
    create_document(b)
    b.expect(b.page.locator('html')).to_have_attribute('data-theme', 'light')
