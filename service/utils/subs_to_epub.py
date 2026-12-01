"""
Convert BBC iPlayer TTML, SRT, or WebVTT TV series subtitles into clean,
readable EPUB / Markdown / TXT eBooks optimized for WeChat Read (微信读书).

Zero external dependencies (Python standard library only).
"""

from __future__ import annotations

import html
import re
import uuid
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, List, Optional, Tuple


KEEP_UPPER = {
    "BBC", "UK", "US", "USA", "TV", "ID", "OK", "DJ", "FM", "AM", "PA",
    "CCTV", "CID", "DCI", "DI", "DS", "DC", "PC", "MP", "PM", "IRA", "FBI",
    "CIA", "MI5", "MI6", "VIP", "VAT", "RAF", "SAS", "BMW", "VW", "I",
}

COLOR_CLASS_MAP = {
    "#ffffffff": "spk-a",
    "#ffff00ff": "spk-b",
    "#00ff00ff": "spk-c",
    "#00ffffff": "spk-d",
    "#ff00ffff": "spk-e",
    "#ff0000ff": "spk-e",
    "white": "spk-a",
    "yellow": "spk-b",
    "lime": "spk-c",
    "green": "spk-c",
    "cyan": "spk-d",
    "aqua": "spk-d",
}


@dataclass
class RawSegment:
    start: float
    end: float
    color: str
    text: str


@dataclass
class Block:
    kind: str  # "dialogue" | "stage" | "scene"
    text: str
    start: float
    end: float
    color: str = "#ffffffff"


def parse_timestamp(ts: str) -> float:
    """Parse HH:MM:SS.mmm, HH:MM:SS,mmm, MM:SS.mmm, or HH:MM:SS into seconds."""
    ts = ts.strip().replace(",", ".")
    parts = ts.split(":")
    if len(parts) == 3:
        h, m, s = parts
        return int(h) * 3600 + int(m) * 60 + float(s)
    if len(parts) == 2:
        m, s = parts
        return int(m) * 60 + float(s)
    return float(ts)


def format_timestamp(seconds: float) -> str:
    total = max(0, int(round(seconds)))
    h = total // 3600
    m = (total % 3600) // 60
    s = total % 60
    if h > 0:
        return f"{h:02d}:{m:02d}:{s:02d}"
    return f"{m:02d}:{s:02d}"


def clean_whitespace(text: str) -> str:
    text = text.replace("\u00a0", " ")
    return re.sub(r"\s+", " ", text).strip()


def normalize_punctuation(text: str) -> str:
    """Ensure clean spacing so WeChat Read tap-to-lookup recognizes every word."""
    text = re.sub(r"\.\.\.(?=[A-Za-z0-9'\"])", "... ", text)
    text = re.sub(r"^\.\.(?!\.)", "...", text)
    text = re.sub(r"\s+([,.;:?!])", r"\1", text)
    text = re.sub(r"\s{2,}", " ", text)
    return text.strip()


def is_stage_direction(text: str, color: str) -> bool:
    """Detect BBC sound effects / stage directions (ALL CAPS white text or music cues)."""
    t = text.strip()
    if not t:
        return False
    if t.startswith("♪") or t.endswith("♪"):
        return True
    if re.match(r"^(MUSIC|SONG|SINGING|ANNOUNCER|TV|RADIO|NEWSREADER|SPEAKING)\b[^a-z]*:", t):
        return True
    letters = [c for c in t if c.isalpha()]
    if not letters:
        return False
    if all(c.isupper() for c in letters):
        if color.lower() not in ("#ffffffff", "white", ""):
            return False
        if len(t.split()) == 1 and t.endswith("!"):
            return False
        return True
    return False


def _sentence_case_caps(s: str) -> str:
    words = s.split()
    out = []
    for i, w in enumerate(words):
        bare = re.sub(r"^[^A-Za-z0-9]+|[^A-Za-z0-9]+$", "", w)
        if bare in KEEP_UPPER:
            out.append(w)
        elif i == 0:
            out.append(w.capitalize())
        else:
            out.append(w.lower())
    return " ".join(out)


def format_stage_direction(text: str) -> str:
    """Convert ALL-CAPS BBC stage cues to readable sentence case while preserving titles/acronyms."""
    t = text.strip()
    if ":" in t:
        prefix, rest = t.split(":", 1)
        prefix_clean = _sentence_case_caps(prefix.strip())
        rest_str = rest.strip()
        rest_letters = [c for c in rest_str if c.isalpha()]
        if rest_letters and all(c.isupper() for c in rest_letters):
            rest_str = _sentence_case_caps(rest_str)
        return f"[{prefix_clean}: {rest_str}]"
    return f"[{_sentence_case_caps(t)}]"


def parse_ttml(path: Path) -> List[RawSegment]:
    """Parse BBC iPlayer TTML XML into speaker-tagged RawSegments."""
    tree = ET.parse(path)
    root = tree.getroot()

    style_colors: dict[str, str] = {}
    xml_id_attr = "{http://www.w3.org/XML/1998/namespace}id"
    for elem in root.iter():
        tag = elem.tag.split("}")[-1]
        if tag == "style":
            sid = elem.attrib.get(xml_id_attr) or elem.attrib.get("id")
            for k, v in elem.attrib.items():
                if k.endswith("color") and not k.endswith("backgroundColor"):
                    if sid:
                        style_colors[sid] = v.lower()

    segments: List[RawSegment] = []
    for elem in root.iter():
        if elem.tag.split("}")[-1] != "p":
            continue
        begin = elem.attrib.get("begin")
        end = elem.attrib.get("end")
        if not begin or not end:
            continue
        start_s = parse_timestamp(begin)
        end_s = parse_timestamp(end)

        p_color = "#ffffffff"
        for sname in elem.attrib.get("style", "").split():
            if sname in style_colors:
                p_color = style_colors[sname]

        runs: List[Tuple[str, str]] = []

        def walk(node: ET.Element, cur_color: str) -> None:
            local = node.tag.split("}")[-1]
            c = cur_color
            for sname in node.attrib.get("style", "").split():
                if sname in style_colors:
                    c = style_colors[sname]
            for k, v in node.attrib.items():
                if k.endswith("color") and not k.endswith("backgroundColor"):
                    c = v.lower()

            if local == "br":
                runs.append((c, " "))
            if node.text:
                runs.append((c, node.text))
            for child in node:
                walk(child, c)
                if child.tail:
                    runs.append((c, child.tail))

        walk(elem, p_color)

        grouped: List[Tuple[str, str]] = []
        for col, txt in runs:
            if not txt:
                continue
            if grouped and grouped[-1][0] == col:
                grouped[-1] = (col, grouped[-1][1] + txt)
            else:
                grouped.append((col, txt))

        for col, txt in grouped:
            cleaned = clean_whitespace(txt)
            if cleaned:
                segments.append(RawSegment(start=start_s, end=end_s, color=col, text=cleaned))

    return segments


def parse_srt_or_vtt(path: Path) -> List[RawSegment]:
    """Parser for standard SRT and WebVTT files (also supports <font color=...>)."""
    raw = path.read_text(encoding="utf-8-sig", errors="replace")
    # Strip WEBVTT header if present
    raw = re.sub(r"^WEBVTT[^\n]*\r?\n+", "", raw, flags=re.IGNORECASE)
    blocks = re.split(r"\r?\n\r?\n+", raw.strip())
    segments: List[RawSegment] = []
    time_re = re.compile(
        r"(\d{1,2}:\d{2}:\d{2}[,.]\d{3}|\d{1,2}:\d{2}[,.]\d{3})\s*-->\s*(\d{1,2}:\d{2}:\d{2}[,.]\d{3}|\d{1,2}:\d{2}[,.]\d{3})"
    )
    font_re = re.compile(r'<font\s+color=["\']([^"\']+)["\']>(.*?)</font>', re.IGNORECASE | re.DOTALL)

    for b in blocks:
        lines = [l.strip() for l in b.splitlines() if l.strip()]
        if not lines:
            continue
        time_idx = -1
        m = None
        for idx, line in enumerate(lines[:2]):
            m = time_re.search(line)
            if m:
                time_idx = idx
                break
        if m is None or time_idx < 0:
            continue
        start_s = parse_timestamp(m.group(1))
        end_s = parse_timestamp(m.group(2))
        body = " ".join(lines[time_idx + 1 :])
        if not body:
            continue

        matches = list(font_re.finditer(body))
        if matches:
            grouped: List[Tuple[str, str]] = []
            for fm in matches:
                col = fm.group(1).lower()
                txt = clean_whitespace(re.sub(r"<[^>]+>", "", fm.group(2)))
                if not txt:
                    continue
                if grouped and grouped[-1][0] == col:
                    grouped[-1] = (col, grouped[-1][1] + " " + txt)
                else:
                    grouped.append((col, txt))
            for col, txt in grouped:
                segments.append(RawSegment(start=start_s, end=end_s, color=col, text=txt))
        else:
            txt = clean_whitespace(re.sub(r"<[^>]+>", "", body))
            if txt:
                # Deduplicate rolling YouTube auto-caption repeats
                if segments and segments[-1].text == txt and (start_s - segments[-1].end) <= 1.0:
                    segments[-1].end = max(segments[-1].end, end_s)
                else:
                    segments.append(RawSegment(start=start_s, end=end_s, color="#ffffffff", text=txt))

    return segments


def parse_subtitle_file(path: Path) -> List[RawSegment]:
    ext = path.suffix.lower()
    if ext == ".ttml":
        return parse_ttml(path)
    return parse_srt_or_vtt(path)


def _ends_sentence(text: str) -> bool:
    t = text.rstrip(" \"'”’)]")
    if not t:
        return True
    if t.endswith("..."):
        return False
    return t[-1] in ".?!。？！"


def _join_texts(prev: str, nxt: str) -> str:
    p = prev.rstrip()
    n = nxt.lstrip()

    if p.endswith("...") and n.startswith(".."):
        n_clean = n.lstrip(".")
        return f"{p} {n_clean}"
    if n.startswith("..") and not n.startswith("..."):
        n_clean = n.lstrip(".")
        if p.endswith((".", "?", "!", ",")):
            return f"{p} {n_clean}"
        return f"{p}... {n_clean}"
    if p.endswith("-") and not p.endswith(" -"):
        return f"{p}{n}"
    return f"{p} {n}"


def build_blocks(
    segments: List[RawSegment],
    scene_gap: float = 18.0,
    merge_gap: float = 3.5,
    max_para_chars: int = 380,
) -> List[Block]:
    """Convert raw subtitle segments into clean dialogue paragraphs, stage notes, and scene breaks."""
    blocks: List[Block] = []
    last_end: Optional[float] = None
    last_timestamp_marker: float = -999.0

    for seg in segments:
        if last_end is not None and (seg.start - last_end) >= scene_gap:
            blocks.append(Block(kind="scene", text=format_timestamp(seg.start), start=seg.start, end=seg.start))
            last_timestamp_marker = seg.start
        elif last_end is None:
            blocks.append(Block(kind="scene", text=format_timestamp(seg.start), start=seg.start, end=seg.start))
            last_timestamp_marker = seg.start

        if is_stage_direction(seg.text, seg.color):
            formatted = format_stage_direction(seg.text)
            if (
                blocks
                and blocks[-1].kind == "stage"
                and blocks[-1].text.lower() == formatted.lower()
                and (seg.start - blocks[-1].end) <= 10.0
            ):
                blocks[-1].end = seg.end
            else:
                blocks.append(Block(kind="stage", text=formatted, start=seg.start, end=seg.end, color=seg.color))
            last_end = max(last_end or 0.0, seg.end)
            continue

        gap = (seg.start - blocks[-1].end) if blocks else 999.0
        can_merge = False
        if blocks and blocks[-1].kind == "dialogue" and blocks[-1].color == seg.color:
            prev_text = blocks[-1].text
            unfinished = (not _ends_sentence(prev_text)) or seg.text.startswith("..")
            if unfinished and gap <= 8.0:
                can_merge = True
            elif gap <= merge_gap and (len(prev_text) + len(seg.text) + 1) <= max_para_chars:
                can_merge = True

        if can_merge:
            blocks[-1].text = _join_texts(blocks[-1].text, seg.text)
            blocks[-1].end = max(blocks[-1].end, seg.end)
        else:
            if (seg.start - last_timestamp_marker) >= 300.0 and blocks and blocks[-1].kind != "scene":
                blocks.append(Block(kind="scene", text=format_timestamp(seg.start), start=seg.start, end=seg.start))
                last_timestamp_marker = seg.start
            blocks.append(Block(kind="dialogue", text=seg.text, start=seg.start, end=seg.end, color=seg.color))

        last_end = max(last_end or 0.0, seg.end)

    for b in blocks:
        if b.kind == "dialogue":
            b.text = normalize_punctuation(b.text)

    return blocks


def parse_episode_meta(filename: str) -> Tuple[int, int, str]:
    """Extract (season, episode, display_title) from filenames like 'S01E01 - To Be a King [p0dvdvxd].en.ttml'."""
    stem = re.sub(r"\.[a-zA-Z]{2,3}(?:-[a-zA-Z0-9]+)?\.(ttml|srt|vtt)$", "", filename, flags=re.IGNORECASE)
    stem = re.sub(r"\.(ttml|srt|vtt)$", "", stem, flags=re.IGNORECASE)
    stem = re.sub(r"\s*\[[a-zA-Z0-9_-]+\]\s*$", "", stem).strip()

    m = re.match(r"^S(\d{1,2})E(\d{1,3})\s*[-–:]?\s*(.*)$", stem, flags=re.IGNORECASE)
    if m:
        season = int(m.group(1))
        ep = int(m.group(2))
        ep_title = m.group(3).strip() or f"Episode {ep}"
        return season, ep, ep_title

    m2 = re.match(r"^(\d{1,3})\s*[-–._]\s*(.*)$", stem)
    if m2:
        ep = int(m2.group(1))
        ep_title = m2.group(2).strip() or f"Episode {ep}"
        return 1, ep, ep_title

    return 1, 0, stem


EPUB_CSS = """\
@charset "UTF-8";

body {
    font-family: Georgia, "Times New Roman", "PingFang SC", "Microsoft YaHei", serif;
    line-height: 1.75;
    margin: 0;
    padding: 0 0.4em;
}

h1.book-title {
    font-size: 1.9em;
    text-align: center;
    margin-top: 2.5em;
    margin-bottom: 0.3em;
    letter-spacing: 0.04em;
}

p.book-subtitle {
    font-size: 1.05em;
    text-align: center;
    opacity: 0.75;
    margin-top: 0;
    margin-bottom: 2em;
}

.meta-box {
    border-top: 1px solid #999;
    border-bottom: 1px solid #999;
    padding: 1em 0.8em;
    margin: 1.5em 0;
    font-size: 0.92em;
    line-height: 1.65;
}

h1.chapter-title {
    font-size: 1.45em;
    margin-top: 1.2em;
    margin-bottom: 0.2em;
    line-height: 1.3;
}

p.chapter-sub {
    font-size: 0.88em;
    opacity: 0.65;
    margin-top: 0;
    margin-bottom: 1.4em;
    letter-spacing: 0.03em;
}

p.dialogue {
    margin: 0.62em 0;
    padding-left: 0.75em;
    text-indent: 0;
    border-left: 2.5px solid #888888;
}

p.spk-a { border-left-color: #7c8594; }
p.spk-b { border-left-color: #c28a2c; }
p.spk-c { border-left-color: #4d8b63; }
p.spk-d { border-left-color: #3a7ca5; }
p.spk-e { border-left-color: #9b5d8f; }

p.stage {
    margin: 0.55em 0;
    padding-left: 0.9em;
    font-style: italic;
    font-size: 0.9em;
    opacity: 0.68;
    text-indent: 0;
}

div.scene-break {
    text-align: center;
    margin: 1.45em 0 0.95em 0;
    font-size: 0.8em;
    letter-spacing: 0.12em;
    opacity: 0.55;
}

div.scene-break span {
    padding: 0 0.6em;
}

dl.glossary dt {
    font-weight: bold;
    margin-top: 0.85em;
}

dl.glossary dd {
    margin-left: 1.2em;
    margin-top: 0.15em;
    opacity: 0.88;
}
"""


THE_GOLD_GLOSSARY_ITEMS = [
    ("Flying Squad (The Sweeney)", "伦敦警察厅专门侦办武装抢劫与重大犯罪的“机动重案组”。"),
    ("The Yard / Scotland Yard", "苏格兰场，即伦敦大都会警察厅（Metropolitan Police）总部。"),
    ("Brink's-Mat", "1983年希思罗机场附近遇劫的安保仓库，失窃约3吨、价值2600万英镑的黄金。"),
    ("bullion", "金条、金块（纯金锭）。"),
    ("fence (n. / v.)", "销赃人；销赃（把赃物转手卖掉）。"),
    ("hooky", "（英式俚语）来路不正的、偷来的、假冒的（如 hooky watches 赃物手表）。"),
    ("nick / nicked", "（英式俚语）偷窃；被警察逮捕（如 nicking the Krays 抓捕克雷兄弟）。"),
    ("villain", "（英式警匪用语）职业罪犯、悍匪。"),
    ("copper / filth / Old Bill", "（英式俚语）警察。"),
    ("bent (cop)", "（英式俚语）腐败的、受贿的黑警。"),
    ("on the take", "收受贿赂、吃回扣。"),
    ("grass / supergrass", "（英式俚语）线人、告密者 / 污点证人。"),
    ("quid", "（英式俚语）英镑（如 two quid an hour 一小时两英镑）。"),
    ("bloke / geezer", "（英式俚语）家伙、男人。"),
    ("guv / gaffer", "（英式俚语）头儿、长官、老板（下属对警官或老大的称呼）。"),
    ("solicitor / brief", "事务律师（英国法律体系中直接对接客户与出庭准备的律师；brief 为俚语“律师”）。"),
    ("lockup", "临时租用的车库、小仓库（常用来藏匿赃物）。"),
    ("smelt / smelt down", "熔炼、回炉（把刻有编号的金条熔化重新铸造以抹去来源）。"),
    ("palm off", "把烫手山芋推给别人；糊弄过去。"),
    ("score / job / blag", "（黑话）大买卖、抢劫行动、收获。"),
    ("bollocks", "（英式粗口）胡说八道、扯淡。"),
    ("bloody / sod / sodding", "（英式常见语气加强词）该死的、非常。"),
    ("Masons (Freemasons)", "共济会（剧中影射1980年代伦敦警界内部的秘密关系网）。"),
    ("over the river", "过泰晤士河（指离开伦敦市中心/苏格兰场，去南伦敦设立独立专案组）。"),
]


def _collect_episode_files(subs_dir: Path, season_filter: Optional[int] = None) -> List[Tuple[Tuple[int, int, str], Path]]:
    """Collect subtitle files in subs_dir, preferring .ttml > .srt > .vtt for the same episode."""
    chosen: dict[Tuple[int, int, str], Path] = {}
    for pattern in ("*.vtt", "*.srt", "*.ttml"):
        for f in sorted(subs_dir.glob(pattern)):
            meta = parse_episode_meta(f.name)
            chosen[meta] = f

    sorted_items = sorted(chosen.items(), key=lambda kv: (kv[0][0], kv[0][1], kv[0][2]))
    if season_filter is not None:
        sorted_items = [item for item in sorted_items if item[0][0] == season_filter]
    return sorted_items


def make_xhtml(title: str, body_html: str) -> str:
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<!DOCTYPE html>\n'
        '<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops" xml:lang="en-GB" lang="en-GB">\n'
        "<head>\n"
        '  <meta charset="UTF-8"/>\n'
        f"  <title>{html.escape(title)}</title>\n"
        '  <link rel="stylesheet" type="text/css" href="styles.css"/>\n'
        "</head>\n"
        "<body>\n"
        f"{body_html}\n"
        "</body>\n"
        "</html>\n"
    )


def render_episode_xhtml(season: int, ep: int, ep_title: str, blocks: List[Block]) -> str:
    heading = f"Series {season}, Episode {ep}: {ep_title}" if ep > 0 else ep_title
    word_count = sum(len(b.text.split()) for b in blocks if b.kind == "dialogue")
    duration = format_timestamp(blocks[-1].end) if blocks else "00:00"

    parts = [
        f'  <h1 class="chapter-title">{html.escape(heading)}</h1>',
        f'  <p class="chapter-sub">Dialogue ~{word_count:,} words · Runtime {duration}</p>',
    ]

    for b in blocks:
        if b.kind == "scene":
            parts.append(f'  <div class="scene-break"><span>— {html.escape(b.text)} —</span></div>')
        elif b.kind == "stage":
            parts.append(f'  <p class="stage">{html.escape(b.text)}</p>')
        else:
            spk_cls = COLOR_CLASS_MAP.get(b.color.lower(), "spk-a")
            parts.append(f'  <p class="dialogue {spk_cls}">{html.escape(b.text)}</p>')

    return make_xhtml(heading, "\n".join(parts))


def render_title_xhtml(book_title: str, subtitle: str, author: str, episode_count: int, total_words: int) -> str:
    body = f"""\
  <h1 class="book-title">{html.escape(book_title)}</h1>
  <p class="book-subtitle">{html.escape(subtitle)}</p>
  <div class="meta-box">
    <p><strong>Creator / Source:</strong> {html.escape(author)}</p>
    <p><strong>Contents:</strong> {episode_count} episodes · ~{total_words:,} dialogue words</p>
    <p><strong>Reading Tips (WeChat Read / 微信读书):</strong></p>
    <ul>
      <li>Left accent bars mark speaker changes in dialogue so you can follow conversations easily in both Light and Dark mode.</li>
      <li>Italic lines in <em>[brackets]</em> indicate sound effects or stage directions.</li>
      <li>Timestamp dividers like <em>— 05:08 —</em> mark scene breaks so you can jump straight to the matching moment while watching.</li>
      <li>Long-press any unfamiliar word in WeChat Read to look it up and save notes.</li>
    </ul>
  </div>"""
    return make_xhtml(book_title, body)


def render_glossary_xhtml(items: Iterable[Tuple[str, str]]) -> str:
    rows = [
        '  <h1 class="chapter-title">British Crime &amp; Slang Quick Guide</h1>',
        '  <p class="chapter-sub">1980s London police &amp; underworld vocabulary frequently heard in The Gold</p>',
        '  <dl class="glossary">',
    ]
    for term, desc in items:
        rows.append(f"    <dt>{html.escape(term)}</dt>")
        rows.append(f"    <dd>{html.escape(desc)}</dd>")
    rows.append("  </dl>")
    return make_xhtml("British Crime & Slang Quick Guide", "\n".join(rows))


def build_epub(
    subs_dir: Path,
    output_epub: Path,
    title: str,
    subtitle: str = "Complete Reading Edition",
    author: str = "Universal Media Downloader",
    include_gold_glossary: bool = False,
    season_filter: Optional[int] = None,
) -> dict:
    sorted_items = _collect_episode_files(subs_dir, season_filter=season_filter)
    if not sorted_items:
        raise FileNotFoundError(f"No .ttml, .srt, or .vtt subtitle files found in {subs_dir}")

    chapters: List[Tuple[str, str, str]] = []
    total_words = 0
    episode_entries = []

    for idx_ep, ((season, ep, ep_title), path) in enumerate(sorted_items, start=1):
        segments = parse_subtitle_file(path)
        blocks = build_blocks(segments)
        words = sum(len(b.text.split()) for b in blocks if b.kind == "dialogue")
        total_words += words
        fname = f"s{season:02d}e{ep:02d}_{idx_ep:03d}.xhtml" if ep == 0 else f"s{season:02d}e{ep:02d}.xhtml"
        nav_label = f"S{season:02d}E{ep:02d} · {ep_title}" if ep > 0 else ep_title
        xhtml = render_episode_xhtml(season, ep, ep_title, blocks)
        episode_entries.append((fname, nav_label, xhtml, words, len(blocks)))

    chapters.append((
        "title.xhtml",
        "Cover & Reading Guide",
        render_title_xhtml(title, subtitle, author, len(episode_entries), total_words),
    ))
    if include_gold_glossary:
        chapters.append((
            "glossary.xhtml",
            "British Crime & Slang Quick Guide",
            render_glossary_xhtml(THE_GOLD_GLOSSARY_ITEMS),
        ))
    for fname, nav_label, xhtml, _, _ in episode_entries:
        chapters.append((fname, nav_label, xhtml))

    book_uuid = f"urn:uuid:{uuid.uuid4()}"
    modified = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    nav_lis = "\n".join(
        f'      <li><a href="{fname}">{html.escape(label)}</a></li>'
        for fname, label, _ in chapters
    )
    nav_xhtml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<!DOCTYPE html>\n'
        '<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops" xml:lang="en-GB" lang="en-GB">\n'
        '<head><meta charset="UTF-8"/><title>Table of Contents</title><link rel="stylesheet" type="text/css" href="styles.css"/></head>\n'
        '<body>\n'
        '  <nav epub:type="toc" id="toc">\n'
        '    <h1>Table of Contents</h1>\n'
        '    <ol>\n'
        f"{nav_lis}\n"
        '    </ol>\n'
        '  </nav>\n'
        '</body>\n'
        '</html>\n'
    )

    ncx_points = []
    for idx, (fname, label, _) in enumerate(chapters, start=1):
        ncx_points.append(
            f'    <navPoint id="navPoint-{idx}" playOrder="{idx}">\n'
            f'      <navLabel><text>{html.escape(label)}</text></navLabel>\n'
            f'      <content src="{fname}"/>\n'
            f'    </navPoint>'
        )
    toc_ncx = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1">\n'
        '  <head>\n'
        f'    <meta name="dtb:uid" content="{book_uuid}"/>\n'
        '    <meta name="dtb:depth" content="1"/>\n'
        '    <meta name="dtb:totalPageCount" content="0"/>\n'
        '    <meta name="dtb:maxPageNumber" content="0"/>\n'
        '  </head>\n'
        f'  <docTitle><text>{html.escape(title)}</text></docTitle>\n'
        '  <navMap>\n'
        + "\n".join(ncx_points) + "\n"
        '  </navMap>\n'
        '</ncx>\n'
    )

    manifest_items = [
        '    <item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>',
        '    <item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>',
        '    <item id="css" href="styles.css" media-type="text/css"/>',
    ]
    spine_items = []
    for idx, (fname, _, _) in enumerate(chapters, start=1):
        cid = f"ch{idx:02d}"
        manifest_items.append(f'    <item id="{cid}" href="{fname}" media-type="application/xhtml+xml"/>')
        spine_items.append(f'    <itemref idref="{cid}"/>')

    content_opf = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<package xmlns="http://www.idpf.org/opf" version="3.0" unique-identifier="BookId" xml:lang="en-GB">\n'
        '  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">\n'
        f'    <dc:identifier id="BookId">{book_uuid}</dc:identifier>\n'
        f'    <dc:title>{html.escape(title)}</dc:title>\n'
        f'    <dc:creator>{html.escape(author)}</dc:creator>\n'
        '    <dc:language>en-GB</dc:language>\n'
        f'    <meta property="dcterms:modified">{modified}</meta>\n'
        '  </metadata>\n'
        '  <manifest>\n'
        + "\n".join(manifest_items) + "\n"
        '  </manifest>\n'
        '  <spine toc="ncx">\n'
        + "\n".join(spine_items) + "\n"
        '  </spine>\n'
        '</package>\n'
    )

    container_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">\n'
        '  <rootfiles>\n'
        '    <rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>\n'
        '  </rootfiles>\n'
        '</container>\n'
    )

    output_epub.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(output_epub, "w") as zf:
        zf.writestr("mimetype", "application/epub+zip", compress_type=zipfile.ZIP_STORED)
        zf.writestr("META-INF/container.xml", container_xml, compress_type=zipfile.ZIP_DEFLATED)
        zf.writestr("OEBPS/content.opf", content_opf, compress_type=zipfile.ZIP_DEFLATED)
        zf.writestr("OEBPS/toc.ncx", toc_ncx, compress_type=zipfile.ZIP_DEFLATED)
        zf.writestr("OEBPS/nav.xhtml", nav_xhtml, compress_type=zipfile.ZIP_DEFLATED)
        zf.writestr("OEBPS/styles.css", EPUB_CSS, compress_type=zipfile.ZIP_DEFLATED)
        for fname, _, xhtml in chapters:
            zf.writestr(f"OEBPS/{fname}", xhtml, compress_type=zipfile.ZIP_DEFLATED)

    return {
        "output": str(output_epub),
        "episodes": len(episode_entries),
        "total_words": total_words,
        "details": [(label, words, nblocks) for _, label, _, words, nblocks in episode_entries],
    }


def build_markdown(
    subs_dir: Path,
    output_md: Path,
    title: str,
    subtitle: str = "Complete Reading Edition",
    season_filter: Optional[int] = None,
) -> dict:
    """Export clean Markdown reading notes (ideal for Obsidian / Notion / Logseq)."""
    sorted_items = _collect_episode_files(subs_dir, season_filter=season_filter)
    if not sorted_items:
        raise FileNotFoundError(f"No .ttml, .srt, or .vtt subtitle files found in {subs_dir}")

    lines: List[str] = [f"# {title}", f"*{subtitle}*", ""]
    total_words = 0

    for (season, ep, ep_title), path in sorted_items:
        segments = parse_subtitle_file(path)
        blocks = build_blocks(segments)
        words = sum(len(b.text.split()) for b in blocks if b.kind == "dialogue")
        total_words += words
        heading = f"Series {season}, Episode {ep}: {ep_title}" if ep > 0 else ep_title
        lines.append(f"## {heading}")
        lines.append("")
        for b in blocks:
            if b.kind == "scene":
                lines.append(f"---")
                lines.append(f"*{b.text}*")
                lines.append("")
            elif b.kind == "stage":
                lines.append(f"> *{b.text}*")
                lines.append("")
            else:
                lines.append(b.text)
                lines.append("")

    output_md.parent.mkdir(parents=True, exist_ok=True)
    output_md.write_text("\n".join(lines), encoding="utf-8")
    return {
        "output": str(output_md),
        "episodes": len(sorted_items),
        "total_words": total_words,
    }
