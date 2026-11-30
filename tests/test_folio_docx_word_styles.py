"""Word style inheritance and theme resolution in real XML, without a sidecar."""

import pytest

from originrag.folio_docx import NS, import_docx
from test_folio_docx_edges import exported, package, without_snapshot


@pytest.mark.parametrize('property_name,mark', [('b', 'bold'), ('i', 'italic'), ('strike', 'strike')])
def test_toggle_properties_resolve_within_chains_then_toggle_between_style_types(property_name, mark):
    styles = f'''<w:style w:type="paragraph" w:styleId="ParaBase"><w:rPr><w:{property_name}/></w:rPr></w:style>
      <w:style w:type="paragraph" w:styleId="Para"><w:basedOn w:val="ParaBase"/><w:rPr><w:{property_name}/></w:rPr></w:style>
      <w:style w:type="character" w:styleId="CharBase"><w:rPr><w:{property_name}/></w:rPr></w:style>
      <w:style w:type="character" w:styleId="Char"><w:basedOn w:val="CharBase"/></w:style>
      <w:style w:type="character" w:styleId="CharOff"><w:basedOn w:val="CharBase"/><w:rPr><w:{property_name} w:val="false"/></w:rPr></w:style>'''
    body = f'''<w:p><w:pPr><w:pStyle w:val="Para"/></w:pPr>
      <w:r><w:t>Paragraph style</w:t></w:r>
      <w:r><w:rPr><w:rStyle w:val="Char"/></w:rPr><w:t>Toggled off</w:t></w:r>
      <w:r><w:rPr><w:rStyle w:val="CharOff"/></w:rPr><w:t>Character off retains paragraph</w:t></w:r>
      <w:r><w:rPr><w:rStyle w:val="Char"/><w:{property_name}/></w:rPr><w:t>Direct on</w:t></w:r>
      <w:r><w:rPr><w:{property_name} w:val="0"/></w:rPr><w:t>Direct off</w:t></w:r></w:p>'''
    imported, _ = import_docx(package(body, styles=styles))
    runs = imported['content']['content'][0]['content']
    assert [({'type': mark} in run.get('marks', [])) for run in runs] == [True, False, True, True, False]


@pytest.mark.parametrize('style_properties,direct,expected', [
    ('<w:b w:val="0"/>', '<w:b/>', True),
    ('<w:b/>', '<w:b w:val="false"/>', False),
    ('<w:b w:val="false"/>', '', False),
    ('<w:b/>', '', True),
])
def test_nearest_style_and_direct_boolean_declarations_replace_earlier_values(style_properties, direct, expected):
    styles = ('''<w:style w:type="paragraph" w:styleId="Base"><w:rPr><w:b/></w:rPr></w:style>
      <w:style w:type="paragraph" w:styleId="Child"><w:basedOn w:val="Base"/><w:rPr>'''
      + style_properties + '</w:rPr></w:style>')
    body = ('<w:p><w:pPr><w:pStyle w:val="Child"/></w:pPr><w:r><w:rPr>' + direct
            + '</w:rPr><w:t>Resolved</w:t></w:r></w:p>')
    imported, _ = import_docx(package(body, styles=styles))
    assert ({'type': 'bold'} in imported['content']['content'][0]['content'][0].get('marks', [])) is expected


def test_word_document_default_is_used_for_unspecified_toggle_levels():
    styles = '''<w:docDefaults><w:rPrDefault><w:rPr><w:b/></w:rPr></w:rPrDefault></w:docDefaults>
      <w:style w:type="paragraph" w:default="1" w:styleId="Normal"/>
      <w:style w:type="character" w:styleId="Off"><w:rPr><w:b w:val="0"/></w:rPr></w:style>'''
    body = '''<w:p><w:r><w:t>Default on</w:t></w:r>
      <w:r><w:rPr><w:rStyle w:val="Off"/></w:rPr><w:t>Character off</w:t></w:r></w:p>'''
    imported, _ = import_docx(package(body, styles=styles))
    runs = imported['content']['content'][0]['content']
    assert [{'type': 'bold'} in run.get('marks', []) for run in runs] == [True, False]


def test_underline_is_not_a_toggle_property():
    styles = '''<w:style w:type="paragraph" w:styleId="Para"><w:rPr><w:u w:val="single"/></w:rPr></w:style>
      <w:style w:type="character" w:styleId="Char"><w:rPr><w:u w:val="single"/></w:rPr></w:style>'''
    body = '''<w:p><w:pPr><w:pStyle w:val="Para"/></w:pPr><w:r><w:rPr><w:rStyle w:val="Char"/></w:rPr><w:t>Still underlined</w:t></w:r></w:p>'''
    imported, _ = import_docx(package(body, styles=styles))
    assert {'type': 'underline'} in imported['content']['content'][0]['content'][0]['marks']


@pytest.mark.parametrize('character_properties,expected', [('', False), ('<w:b/>', False), ('<w:b w:val="0"/>', True)])
def test_explicit_paragraph_false_resets_true_document_default(character_properties, expected):
    styles = ('''<w:docDefaults><w:rPrDefault><w:rPr><w:b/></w:rPr></w:rPrDefault></w:docDefaults>
      <w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:rPr><w:b w:val="0"/></w:rPr></w:style>
      <w:style w:type="character" w:styleId="Char"><w:rPr>''' + character_properties + '</w:rPr></w:style>')
    body = '<w:p><w:r><w:rPr><w:rStyle w:val="Char"/></w:rPr><w:t>Resolved</w:t></w:r></w:p>'
    imported, _ = import_docx(package(body, styles=styles))
    assert ({'type': 'bold'} in imported['content']['content'][0]['content'][0].get('marks', [])) is expected


def theme_parts(*, target='theme/theme1.xml', mode='', palette=None):
    theme = (f'<a:theme xmlns:a="{NS["a"]}"><a:themeElements>'
             '<a:fontScheme name="Office"><a:majorFont><a:latin typeface="Aptos Display"/></a:majorFont>'
             '<a:minorFont><a:latin typeface="Aptos"/></a:minorFont></a:fontScheme>'
             '<a:clrScheme name="Office">' + (palette if palette is not None else
             '<a:dk1><a:sysClr val="windowText" lastClr="102030"/></a:dk1>'
             '<a:lt1><a:sysClr val="window" lastClr="FFFFFF"/></a:lt1>'
             '<a:accent1><a:srgbClr val="4F81BD"/></a:accent1>'
             '<a:accent2><a:srgbClr val="C0504D"/></a:accent2>') + '</a:clrScheme></a:themeElements></a:theme>')
    relationships = (f'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                     f'<Relationship Id="theme1" Type="{NS["r"]}/theme" Target="{target}" {mode}/>'
                     f'<Relationship Id="settings" Type="{NS["r"]}/settings" Target="settings.xml"/>'
                     '</Relationships>')
    return {'word/_rels/document.xml.rels': relationships, 'word/theme/theme1.xml': theme,
            'word/settings.xml': f'<w:settings xmlns:w="{NS["w"]}"/>'}


def run_style(node):
    return next((m['attrs'] for m in node.get('marks', []) if m['type'] == 'textStyle'), {})


def test_theme_fonts_colors_and_direct_overrides_survive_native_round_trip():
    styles = '''<w:docDefaults><w:rPrDefault><w:rPr>
      <w:rFonts w:asciiTheme="minorHAnsi" w:hAnsiTheme="minorHAnsi"/>
      <w:color w:themeColor="text1"/></w:rPr></w:rPrDefault></w:docDefaults>
      <w:style w:type="paragraph" w:styleId="ThemeHeading"><w:rPr>
      <w:rFonts w:asciiTheme="majorHAnsi"/><w:color w:val="000000" w:themeColor="accent1"/>
      </w:rPr></w:style>'''
    body = '''<w:p><w:r><w:t>Theme body</w:t></w:r></w:p>
      <w:p><w:pPr><w:pStyle w:val="ThemeHeading"/></w:pPr>
      <w:r><w:t>Theme heading</w:t></w:r>
      <w:r><w:rPr><w:rFonts w:ascii="Arial"/><w:color w:val="123456"/></w:rPr><w:t>Direct</w:t></w:r></w:p>'''
    imported, _ = import_docx(package(body, styles=styles, extra=theme_parts()))
    blocks = imported['content']['content']
    assert run_style(blocks[0]['content'][0]) == {'fontFamily': 'Aptos', 'color': '#102030'}
    assert run_style(blocks[1]['content'][0]) == {'fontFamily': 'Aptos Display', 'color': '#4F81BD'}
    assert run_style(blocks[1]['content'][1]) == {'fontFamily': 'Arial', 'color': '#123456'}
    reopened, _ = import_docx(without_snapshot(exported(*blocks)))
    assert run_style(reopened['content']['content'][1]['content'][0])['fontFamily'] == 'Aptos Display'
    assert run_style(reopened['content']['content'][1]['content'][1])['color'] == '#123456'


def test_theme_reference_in_a_child_style_replaces_inherited_explicit_font():
    styles = '''<w:style w:type="paragraph" w:styleId="Base"><w:rPr><w:rFonts w:ascii="Arial"/></w:rPr></w:style>
      <w:style w:type="paragraph" w:styleId="Child"><w:basedOn w:val="Base"/><w:rPr><w:rFonts w:asciiTheme="majorHAnsi"/></w:rPr></w:style>'''
    body = '<w:p><w:pPr><w:pStyle w:val="Child"/></w:pPr><w:r><w:t>Theme overrides parent font</w:t></w:r></w:p>'
    imported, _ = import_docx(package(body, styles=styles, extra=theme_parts()))
    assert run_style(imported['content']['content'][0]['content'][0])['fontFamily'] == 'Aptos Display'


def test_theme_color_mapping_applies_to_text_and_table_backgrounds():
    extra = theme_parts()
    extra['word/settings.xml'] = (f'<w:settings xmlns:w="{NS["w"]}"><w:clrSchemeMapping '
                                 'w:t1="accent2" w:bg1="accent1"/></w:settings>')
    body = '''<w:tbl><w:tr><w:tc><w:tcPr><w:shd w:themeFill="background1"/></w:tcPr>
      <w:p><w:r><w:rPr><w:color w:themeColor="text1"/></w:rPr><w:t>Mapped theme</w:t></w:r></w:p>
      </w:tc></w:tr></w:tbl>'''
    imported, _ = import_docx(package(body, extra=extra))
    cell = imported['content']['content'][0]['content'][0]['content'][0]
    assert cell['attrs']['backgroundColor'] == '#4F81BD'
    assert run_style(cell['content'][0]['content'][0])['color'] == '#C0504D'


@pytest.mark.parametrize('attributes,expected', [
    ('w:themeTint="99"', '#95B3D7'),
    ('w:themeTint="99" w:themeShade="00"', '#95B3D7'),
    ('w:themeShade="00"', '#000000'),
    ('w:themeTint="00"', '#FFFFFF'),
    ('w:themeTint="FF"', '#4F81BD'),
    ('w:themeShade="FF"', '#4F81BD'),
])
def test_theme_tint_and_shade_follow_word_luminance_and_tint_precedence(attributes, expected):
    # The 4F81BD -> 95B3D7 example is published in MS-OI29500 17.3.2.6.
    body = f'<w:p><w:r><w:rPr><w:color w:themeColor="accent1" {attributes}/></w:rPr><w:t>Tinted</w:t></w:r></w:p>'
    imported, _ = import_docx(package(body, extra=theme_parts()))
    assert run_style(imported['content']['content'][0]['content'][0])['color'] == expected


@pytest.mark.parametrize('extra', [{}, theme_parts(target='theme/missing.xml'),
                                 theme_parts(target='https://example.invalid/theme.xml', mode='TargetMode="External"'),
                                 theme_parts(palette='<a:accent1><a:srgbClr val="invalid"/></a:accent1>')])
def test_missing_external_or_invalid_theme_uses_saved_color_and_font_fallbacks(extra):
    body = '''<w:p><w:r><w:rPr><w:rFonts w:ascii="Arial" w:asciiTheme="missingFont"/>
      <w:color w:themeColor="accent1" w:val="123456"/></w:rPr><w:t>Readable fallback</w:t></w:r></w:p>'''
    imported, warnings = import_docx(package(body, extra=extra))
    assert run_style(imported['content']['content'][0]['content'][0]) == {'fontFamily': 'Arial', 'color': '#123456'}
    assert any('fallback' in warning for warning in warnings)


def test_direct_highlight_fill_replaces_inherited_theme_shading():
    styles = '''<w:style w:type="paragraph" w:styleId="Base"><w:rPr>
      <w:shd w:fill="0000FF" w:themeFill="accent1"/></w:rPr></w:style>'''
    body = '''<w:p><w:pPr><w:pStyle w:val="Base"/></w:pPr><w:r><w:rPr>
      <w:shd w:fill="00FF00"/></w:rPr><w:t>Explicit green</w:t></w:r></w:p>'''
    imported, _ = import_docx(package(body, styles=styles,
                                    extra=theme_parts(palette='<a:accent1><a:srgbClr val="0000FF"/></a:accent1>')))
    assert imported['content']['content'][0]['content'][0]['marks'] == [
        {'type': 'highlight', 'attrs': {'color': '#00FF00'}}]


def test_malformed_theme_xml_is_rejected_without_partial_import():
    extra = theme_parts()
    extra['word/theme/theme1.xml'] = '<invalid>'
    with pytest.raises(ValueError, match='invalid XML'):
        import_docx(package('<w:p><w:r><w:t>Body</w:t></w:r></w:p>', extra=extra))


def test_invalid_theme_modifier_uses_saved_rgb_fallback():
    body = '''<w:p><w:r><w:rPr><w:color w:val="123456" w:themeColor="accent1" w:themeTint="invalid"/>
      </w:rPr><w:t>Fallback</w:t></w:r></w:p>'''
    imported, warnings = import_docx(package(body, extra=theme_parts()))
    assert run_style(imported['content']['content'][0]['content'][0])['color'] == '#123456'
    assert any('invalid Word theme tint/shade' in warning for warning in warnings)
