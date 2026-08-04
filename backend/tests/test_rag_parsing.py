"""Unit tests for the legal corpus text parser (milestone 4)."""

from datetime import date

import pytest

from app.rag.parsing import (
    ParsedArticle,
    ParsedLaw,
    parse_corpus_text,
    parse_history_dates,
)


SAMPLE_LAW = """# 中华人民共和国劳动法

1994年7月5日 第八届全国人民代表大会常务委员会第八次会议通过

2009年8月27日 第十一届全国人民代表大会常务委员会第十次会议《关于修改部分法律的决定》修正

2018年12月29日 第十三届全国人民代表大会常务委员会第七次会议《关于修改〈中华人民共和国劳动法〉等七部法律的决定》第二次修正

<!-- INFO END -->

## 第一章 总则

第一条 为了保护劳动者的合法权益，调整劳动关系，建立和维护适应社会主义市场经济的劳动制度，促进经济发展和社会进步，根据宪法，制定本法。

第二条 在中华人民共和国境内的企业、个体经济组织和与之形成劳动关系的劳动者，适用本法。
国家机关、事业组织、社会团体和与之建立劳动合同关系的劳动者，依照本法执行。

## 第二章 促进就业

第十条 国家通过促进经济和社会发展，创造就业条件，扩大就业机会。

第十一条 地方各级人民政府应当采取措施，发展多种类型的职业介绍机构，提供就业服务。
"""


def test_parse_corpus_text_extracts_law_metadata():
    law = parse_corpus_text(SAMPLE_LAW, source="legal_knowledge/劳动法.txt")
    assert isinstance(law, ParsedLaw)
    assert law.title == "中华人民共和国劳动法"
    assert law.agency == "全国人民代表大会常务委员会"
    assert law.region == "全国"
    assert law.effective_date == date(2018, 12, 29)
    assert law.expiry_date is None
    assert law.version == "2018-12-29"
    assert law.source == "legal_knowledge/劳动法.txt"


def test_parse_corpus_text_extracts_articles_with_content():
    law = parse_corpus_text(SAMPLE_LAW, source="sample")
    articles = law.articles
    assert [article.article_no for article in articles] == [
        "第一条",
        "第二条",
        "第十条",
        "第十一条",
    ]
    first = articles[0]
    assert isinstance(first, ParsedArticle)
    assert first.article_no == "第一条"
    assert "保护劳动者的合法权益" in first.content
    assert "根据宪法，制定本法" in first.content
    second = articles[1]
    assert "国家机关、事业组织、社会团体" in second.content


def test_parse_history_dates_orders_and_formats():
    dates = parse_history_dates(
        [
            "1994年7月5日 第八届全国人民代表大会常务委员会第八次会议通过",
            "2009年8月27日 第十一届全国人民代表大会常务委员会第十次会议《关于修改部分法律的决定》修正",
        ]
    )
    assert dates == [date(1994, 7, 5), date(2009, 8, 27)]


def test_parse_corpus_text_missing_info_marker_still_parses():
    text = (
        "# 中华人民共和国合同法\n\n"
        "1999年3月15日 第九届全国人民代表大会第二次会议通过\n\n"
        "第一条 为了保护合同当事人的合法权益，维护社会经济秩序，制定本法。\n"
    )
    law = parse_corpus_text(text, source="sample")
    assert law.title == "中华人民共和国合同法"
    assert law.agency == "全国人民代表大会"
    assert law.effective_date == date(1999, 3, 15)
    assert len(law.articles) == 1


def test_parse_corpus_text_gbk_encoding():
    encoded = SAMPLE_LAW.encode("gb18030")
    law = parse_corpus_text(encoded, source="gbk-sample")
    assert law.title == "中华人民共和国劳动法"


def test_parse_corpus_text_rejects_empty_and_missing_title():
    with pytest.raises(ValueError):
        parse_corpus_text("", source="empty")
    with pytest.raises(ValueError):
        parse_corpus_text("第一条 没有标题的法律文本\n", source="no-title")
