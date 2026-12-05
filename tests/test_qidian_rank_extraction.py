from bs4 import BeautifulSoup

from pachong.qidian import _explicit_rank_for_link, parse_update_time_text


def test_update_time_text_parser_handles_supported_formats_and_invalid_dates():
    assert parse_update_time_text("2026-10-25 23:51:00").isoformat() == "2026-10-25T23:51:00+08:00"
    assert parse_update_time_text("2026-10-25 23:51").isoformat() == "2026-10-25T23:51:00+08:00"
    assert parse_update_time_text("2026-02-30 12:00:00") is None
    assert parse_update_time_text("") is None


def test_reward_parser_reports_missing_and_parse_failure_separately():
    from pachong.qidian import parse_reward_people_text

    assert parse_reward_people_text("本周打赏人数 0") == ("0", "parsed")
    assert parse_reward_people_text("本周打赏人数 暂无") == ("", "parse_failed")
    assert parse_reward_people_text("其他页面文本") == ("", "not_provided")


def _link(html):
    soup = BeautifulSoup(html, "html.parser")
    return soup.select_one("a[href*=\"/book/\"]")


def test_rank_comes_from_explicit_source_attributes_not_enumeration():
    link = _link("<li data-rid='7'><span class='rank-tag'>7</span><a href='/book/123/'>fixture</a></li>")
    assert _explicit_rank_for_link(link) == 7


def test_missing_source_rank_is_not_inferred():
    link = _link("<li><span class='rank-tag'>7</span><a href='/book/123/'>fixture</a></li>")
    assert _explicit_rank_for_link(link) is None


def test_conflicting_source_rank_and_badge_is_rejected():
    link = _link("<li data-rid='7'><span class='rank-tag'>8</span><a href='/book/123/'>fixture</a></li>")
    assert _explicit_rank_for_link(link) is None
