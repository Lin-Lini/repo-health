import xml.etree.ElementTree as ET

from repohealth.api.badge import category_badge, color_for, score_badge


def test_color_thresholds():
    assert color_for(85) == color_for(70) != color_for(69)
    assert color_for(None) == "#9f9f9f"


def test_score_badge_is_valid_svg_with_value():
    svg = score_badge(74.2)
    root = ET.fromstring(svg)
    assert root.tag.endswith("svg")
    assert "74/100" in svg
    assert int(root.attrib["width"]) > 60


def test_badge_without_score_says_no_data():
    assert "нет данных" in score_badge(None)


def test_category_badge_no_data():
    svg = category_badge("security", None, "no_data")
    assert "no data" in svg and "security" in svg
    ET.fromstring(svg)


def test_badge_link_wraps_content():
    svg = score_badge(50, link="https://example.com/x")
    assert "<a " in svg and "</a>" in svg
    ET.fromstring(svg)


def test_badge_user_text_cannot_add_svg_attributes():
    svg = score_badge(50, label='" onload="alert(1)', link='https://example.com/" onload="alert(1)')
    root = ET.fromstring(svg)
    assert "onload" not in root.attrib
    anchor = next(element for element in root.iter() if element.tag.endswith("a"))
    assert "onload" not in anchor.attrib
    assert root.attrib["aria-label"].startswith('" onload="alert(1): 50/100')
