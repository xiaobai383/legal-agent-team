"""Parser for the legacy legal corpus text files (milestone 4).

File layout (UTF-8, GB18030 tolerated):

    # 中华人民共和国劳动法
    <history lines with dates, e.g.>
    2018年12月29日 第十三届全国人民代表大会常务委员会第七次会议...修正
    <!-- INFO END -->
    ## 第一章 总则
    第一条 内容...
    第二条 内容...

The parser extracts the law-level metadata and one record per article. The
effective date/version is the latest amendment date found in the header
heuristic; the corpus files do not carry explicit enforcement dates.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from typing import Sequence

from app.rag.provenance import content_sha256


_HEADING_RE = re.compile(r"^#\s+(.+?)\s*$")
_ARTICLE_RE = re.compile(r"^(第[一二三四五六七八九十百千万零〇0-9]+条)")
_HISTORY_DATE_RE = re.compile(
    r"(?P<year>\d{4})年(?P<month>\d{1,2})月(?P<day>\d{1,2})日"
)
_AGENCY_RE = re.compile(
    r"(全国人民代表大会常务委员会|全国人民代表大会|国务院|最高人民法院|最高人民检察院|"
    r"全国人民代表大会及其常务委员会)"
)
_INFO_END = "<!-- INFO END -->"


@dataclass(frozen=True)
class ParsedArticle:
    article_no: str
    content: str
    content_hash: str


@dataclass(frozen=True)
class ParsedLaw:
    title: str
    agency: str | None
    region: str
    effective_date: date | None
    expiry_date: date | None
    version: str
    source: str
    articles: Sequence[ParsedArticle]


def _decode(data: str | bytes) -> str:
    if isinstance(data, str):
        return data
    for encoding in ("utf-8-sig", "gb18030"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise ValueError("Unsupported corpus text encoding")


def parse_history_dates(lines: Sequence[str]) -> list[date]:
    dates: list[date] = []
    for line in lines:
        match = _HISTORY_DATE_RE.search(line)
        if match is None:
            continue
        dates.append(
            date(int(match.group("year")), int(match.group("month")), int(match.group("day")))
        )
    return dates


def _detect_agency(history_lines: Sequence[str]) -> str | None:
    for line in reversed(list(history_lines)):
        match = _AGENCY_RE.search(line)
        if match is not None:
            return match.group(1)
    return None


def parse_corpus_text(data: str | bytes, *, source: str) -> ParsedLaw:
    """Parse one law file into a law-level record plus per-article records."""
    text = _decode(data)
    lines = text.splitlines()
    title: str | None = None
    header_lines: list[str] = []
    body_start = len(lines)
    for index, line in enumerate(lines):
        stripped = line.strip()
        if title is None:
            heading = _HEADING_RE.match(stripped)
            if heading is not None:
                title = heading.group(1).strip()
                continue
            if not stripped and title is None:
                continue
        else:
            if _INFO_END in stripped:
                body_start = index + 1
                break
            # Files without the INFO marker: the body begins at the first
            # chapter heading or article line.
            if stripped.startswith("##") or _ARTICLE_RE.match(stripped):
                body_start = index
                break
            header_lines.append(stripped)
    if title is None:
        raise ValueError("Corpus text is missing a law title (# heading)")

    header_dates = parse_history_dates(header_lines)
    version = header_dates[-1].isoformat() if header_dates else "unknown"
    effective_date = header_dates[-1] if header_dates else None

    articles: list[ParsedArticle] = []
    current_no: str | None = None
    current_parts: list[str] = []
    for line in lines[body_start:]:
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        article_match = _ARTICLE_RE.match(stripped)
        if article_match is not None:
            if current_no is not None:
                articles.append(_build_article(current_no, current_parts))
            current_no = article_match.group(1)
            current_parts = [stripped[len(current_no):].strip()]
            continue
        if current_no is not None:
            current_parts.append(stripped)
    if current_no is not None:
        articles.append(_build_article(current_no, current_parts))

    if not articles:
        raise ValueError(f"Corpus text for '{title}' contains no articles")

    return ParsedLaw(
        title=title,
        agency=_detect_agency(header_lines),
        region="全国",
        effective_date=effective_date,
        expiry_date=None,
        version=version,
        source=source,
        articles=tuple(articles),
    )


def _build_article(article_no: str, parts: Sequence[str]) -> ParsedArticle:
    content = "".join(parts)
    return ParsedArticle(
        article_no=article_no,
        content=content,
        content_hash=content_sha256(content),
    )
