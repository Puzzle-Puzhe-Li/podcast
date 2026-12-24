"""每日神经科学英语听力：本地一站式生成（DeepSeek 写稿 → tts 音频 → 飞书文档）。"""
import argparse
import asyncio
import json
import os
import pathlib
import re
import sys
import urllib.parse
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone

import requests
from mutagen.mp3 import MP3

import feishu_doc
import tts

ROOT = pathlib.Path(__file__).resolve().parent
NEWS_DIR = ROOT / "news"
OUT_DIR = ROOT / "神经科学脑机接口英语新闻"
BEIJING = timezone(timedelta(hours=8))
UA = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36",
    "Accept": "application/rss+xml, application/xml, text/xml, */*",
}

RSS_FEEDS = [
    "https://www.nature.com/nature.rss",
    "https://www.nature.com/neuro.rss",
    "https://www.nature.com/nbt.rss",
    "https://www.nature.com/subjects/neuroscience.rss",
    "https://www.science.org/rss/news_current.xml",
    "https://www.sciencedaily.com/rss/mind_brain.xml",
    "https://medicalxpress.com/rss-feed/",
]

SYSTEM_PROMPT = """你是一位专业的神经科学科普写手，为英语学习者制作「每日英语听力」材料。请严格遵循以下规范完成本次任务。

【选材规则（优先级从高到低）】
1. 只选发布日期在最近 7 天内的新闻。
2. 领域排序：脑机接口（brain-computer / brain-machine interface、神经接口、脑植入、神经解码、ECoG、运动想象等）> 运动神经科学（运动皮层、运动控制、脊髓、假肢、运动学习）> 认知/系统神经科学 > 环路/分子神经科学 > 一般生物学 > 人工智能。
3. 优先高影响力期刊、有明确应用前景的话题。
4. 严禁重复报道：若候选新闻的主题与「已报道清单」中的标题相同或高度相似（同一论文 / 同一研究 / 同一事件），视为重复，必须跳过并改选下一条。

【语言与难度】
- 美式英语，口语化、自然，适合"听"。
- 面向有专业背景的听众，约 CEFR C1，用词与概念可较深。
- 脑机接口、运动神经科学领域的常见概念（如 BCI、ALS、脊髓损伤、运动皮层、神经元、电极、解码、自由度等）不要再加通俗解释；仅对罕见或全新的术语作简短说明。

【篇幅与结构】
- 英文正文 130~150 词，目标约 140 词（约 60 秒朗读）。词数只统计英文单词，中文译文不计入。
- 约 3~4 个自然段，每段 2~4 句。
- 结构：开场引入 → 主体（背景、方法、关键发现）→ 意义与展望。

【输出格式（极其重要）】
- content 就是最终的 .txt 正文：每个自然段先用一整段英文（段内句子用空格连写、不换行），空一行，再写这段对应的整段中文译文（段内句子直接连写、不换行）；段与段之间再空一行。
- 英文与中文必须逐句一一对应（英文 N 句，中文也 N 句），每句以清晰的句末标点结尾。
- 不要写标题、日期、来源、生词表；不要用序号、`||`、`====` 或 markdown 代码块。

【最终输出】
只输出一个 JSON 对象：{"title": "英文标题", "content": "正文"}。"""


def load_env():
    path = ROOT / ".env"
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def _local(tag):
    return tag.rsplit("}", 1)[-1]


def _find(node, name):
    for el in node:
        if _local(el.tag) == name:
            return el
    return None


def _text(node, name):
    el = _find(node, name)
    return (el.text or "").strip() if el is not None else ""


def _parse_date(value):
    value = (value or "").strip()
    if not value:
        return None
    try:
        from email.utils import parsedate_to_datetime

        dt = parsedate_to_datetime(value)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except Exception:
        pass
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except Exception:
        return None


def _is_recent(value, days=7):
    dt = _parse_date(value)
    if dt is None:
        return True
    return datetime.now(timezone.utc) - dt <= timedelta(days=days)


def fetch_news():
    items = []
    for url in RSS_FEEDS:
        try:
            resp = requests.get(url, headers=UA, timeout=20)
            resp.raise_for_status()
            root = ET.fromstring(resp.content)
            nodes = [e for e in root.iter() if _local(e.tag) in ("item", "entry")]
            kept = 0
            for node in nodes:
                title = _text(node, "title")
                if not title:
                    continue
                if _local(node.tag) == "entry":
                    link_el = _find(node, "link")
                    link = (link_el.get("href") or "").strip() if link_el is not None else ""
                    date = _text(node, "updated") or _text(node, "published")
                else:
                    link = _text(node, "link")
                    date = _text(node, "pubDate") or _text(node, "date")
                if not _is_recent(date):
                    continue
                desc = _text(node, "description") or _text(node, "summary") or _text(node, "content")
                desc = re.sub(r"<[^>]+>", " ", desc)
                desc = re.sub(r"\s+", " ", desc).strip()
                items.append({"title": title, "link": link, "date": date, "summary": desc[:500]})
                kept += 1
            print(f"      [ok] {url} -> {kept} 条")
        except Exception as e:
            print(f"      [warn] 抓取失败 {url}: {e}")
    return items


def load_reported(days=7):
    """取 news 目录最近 days 天的 .txt：返回 [(标题, 首段英文片段)]，供 DeepSeek 判重。"""
    cutoff = (datetime.now(BEIJING) - timedelta(days=days)).date()
    rows = []
    for p in sorted(NEWS_DIR.glob("*.txt")):
        m = re.match(r"^(\d{4}-\d{2}-\d{2})\s+(.+)$", p.stem)
        if not m:
            continue
        try:
            day = datetime.strptime(m.group(1), "%Y-%m-%d").date()
        except ValueError:
            continue
        if day < cutoff:
            continue
        snippet = ""
        try:
            text = p.read_text(encoding="utf-8")
            for block in re.split(r"\n\s*\n", text):
                for raw in block.split("\n"):
                    line = raw.split("||")[0].strip()
                    if not line or re.fullmatch(r"[=\-\s|]+", line) or _ZH_RE.search(line):
                        continue
                    snippet = re.sub(r"\s+", " ", line)[:100]
                    break
                if snippet:
                    break
        except Exception:
            pass
        rows.append((m.group(2).strip(), snippet))
    return rows


SOURCES_FILE = ROOT / "sources.json"


def load_sources():
    """已用过的新闻原文链接：{txt 文件名（不含扩展名）: url}，用于确定性判重。"""
    try:
        return json.loads(SOURCES_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def record_source(txt_path, url):
    if not url:
        return
    data = load_sources()
    data[txt_path.stem] = url
    SOURCES_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def deepseek_chat(messages):
    api_key = os.environ.get("DEEPSEEK_API_KEY", "")
    if not api_key:
        raise RuntimeError("缺少 DEEPSEEK_API_KEY，请在 f:\\podcast\\.env 中填写")
    payload = {
        "model": os.environ.get("DEEPSEEK_MODEL", "deepseek-chat"),
        "messages": messages,
        "response_format": {"type": "json_object"},
        "temperature": 0.7,
    }
    resp = requests.post(
        "https://api.deepseek.com/chat/completions",
        json=payload,
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        timeout=300,
    )
    resp.raise_for_status()
    content = resp.json()["choices"][0]["message"]["content"].strip()
    content = re.sub(r"^```(?:json)?\s*", "", content)
    content = re.sub(r"\s*```$", "", content)
    return json.loads(content)


_ZH_RE = re.compile(r"[\u4e00-\u9fff]")


def normalize_content(content):
    """把模型输出归一到「英文整段 → 空行 → 中文整段」交替的 txt 格式，避免单换行导致解析错位。"""
    groups = []  # [[kind, text], ...]
    for raw in content.replace("\r\n", "\n").split("\n"):
        line = raw.strip()
        if not line or set(line) <= {"=", "-", "*", "—"}:
            continue
        line = re.sub(r"^\s*\d+\s*[.、)）]\s*", "", line)
        kind = "zh" if _ZH_RE.search(line) else "en"
        if groups and groups[-1][0] == kind:
            groups[-1][1] = groups[-1][1] + ("" if kind == "zh" else " ") + line
        else:
            groups.append([kind, line])

    paragraphs = []
    i = 0
    while i < len(groups):
        if groups[i][0] != "en":
            i += 1
            continue
        en = groups[i][1]
        zh = ""
        if i + 1 < len(groups) and groups[i + 1][0] == "zh":
            zh = groups[i + 1][1]
            i += 2
        else:
            i += 1
        paragraphs.append("\n\n".join(part for part in (en, zh) if part))
    return "\n\n\n".join(paragraphs)


def validate(content):
    paragraphs = tts.parse_txt(content)
    en_words = sum(len(en.split()) for para in paragraphs for en, _ in para)
    return len(paragraphs), en_words


MIN_EN_WORDS = 130
MIN_PARAGRAPHS = 3


def _title_words(text):
    return {w.lower().strip(".,:;'\"()[]") for w in text.split() if len(w) > 3}


def _domain(url):
    return urllib.parse.urlsplit(url).netloc.lower().replace("www.", "")


def clean_references(raw_refs, picked, title):
    """只保留抓取列表里真实存在的链接，最多 3 条；不足时用同主题条目（不同域名）补齐。"""
    allowed = {it["link"]: it["title"] for it in picked if it.get("link")}
    refs, seen, domains = [], set(), set()

    def add(name, url):
        if not url or url in seen or url not in allowed or len(refs) >= 3:
            return
        refs.append({"title": (name or allowed[url]).strip()[:120], "url": url})
        seen.add(url)
        domains.add(_domain(url))

    for ref in raw_refs or []:
        add((ref.get("title") or "").strip(), (ref.get("url") or "").strip())

    if len(refs) < 3:
        words = _title_words(title)
        scored = sorted(
            ((len(words & _title_words(it["title"])), it) for it in picked if it.get("link")),
            key=lambda pair: -pair[0],
        )
        for score, it in scored:
            if len(refs) >= 3 or score <= 1:
                break
            if _domain(it["link"]) in domains:
                continue
            add(it["title"], it["link"])

    if not refs:
        words = _title_words(title)
        best, best_score = None, 0
        for it in picked:
            if not it.get("link"):
                continue
            score = len(words & _title_words(it["title"]))
            if score > best_score:
                best, best_score = it, score
        if best:
            refs.append({"title": best["title"][:120], "url": best["link"]})
    return refs


def filter_reported(items, reported, threshold=0.6):
    """剔除与已报道标题高度重合、或原文链接已用过的候选，降低重复选题概率。"""
    reported_words = [_title_words(title) for title, _ in reported if title.strip()]
    used_links = set(load_sources().values())
    kept, dropped = [], 0
    for it in items:
        if it.get("link") in used_links:
            dropped += 1
            continue
        words = _title_words(it["title"])
        if words and any(len(words & rw) / len(words) >= threshold for rw in reported_words):
            dropped += 1
            continue
        kept.append(it)
    if dropped:
        print(f"      预筛掉 {dropped} 条与已报道重复的候选")
    return kept


def call_deepseek(items, reported):
    picked = items[:40]
    dedup_block = ""
    if reported:
        listed = "\n".join(f"- {title} | {snippet}" for title, snippet in reported)
        dedup_block = (
            "【已报道清单】以下是过去已经生成过的新闻（标题 | 正文开头）。"
            "只要主题、研究、试验或事件与之相同/高度相似，即使标题措辞不同，也算重复：\n"
            f"{listed}\n\n"
        )
    obj = {}
    for attempt in range(3):
        news_text = "\n".join(
            f"[{i}] {it['title']} | {it['date']} | {it['summary']}" for i, it in enumerate(picked)
        )
        user = (
            f"{dedup_block}"
            "【候选新闻】（编号 | 标题 | 日期 | 摘要）：\n"
            f"{news_text}\n\n"
            "请从中选 1 条最值得写的新闻（须在最近 7 天内），按系统提示的规范写稿。\n"
            "先自查：若所选新闻与【已报道清单】里任何一条是同一论文/研究/试验/事件，"
            '直接只返回 {"duplicate": "清单里重复的那条标题"}，不要写正文。\n'
            "否则给出 1~3 条参考链接：优先所选新闻的原文链接，必要时补同主题期刊或机构官网页面；"
            "url 必须从候选列表中原样复制，禁止编造或改写。\n"
            '只输出 JSON：{"title": "英文标题", "content": "正文", '
            '"references": [{"title": "链接标题", "url": "原文链接"}]}。'
        )
        obj = deepseek_chat([
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user},
        ])
        if not obj.get("duplicate"):
            break
        dup = str(obj["duplicate"])[:80]
        print(f"      命中已报道（{dup}），第 {attempt + 1} 次换选 ...")
        dup_words = _title_words(dup)
        picked = [
            it for it in picked
            if not (len(dup_words & _title_words(it["title"])) >= 3 or it["title"] in dup)
        ]

    title = obj["title"].strip()
    content = normalize_content(obj["content"])
    references = clean_references(obj.get("references"), picked, title)

    # 词数/段数不达标时，保持同一标题、同一新闻，只让 DeepSeek 改稿（不重新选材，避免触发查重）
    for attempt in range(2):
        para_count, en_words = validate(content)
        if en_words >= MIN_EN_WORDS and para_count >= MIN_PARAGRAPHS:
            break
        print(f"      词数 {en_words}/段数 {para_count} 不达标，第 {attempt + 1} 次改稿 ...")
        rewrite_user = (
            f"上一稿英文只有 {en_words} 个单词（要求 130~150，中文不计入），"
            f"且只有 {para_count} 个自然段（要求 3~4 段）。\n"
            f'请保持【同一篇新闻】和【同一个标题 "{title}"】不变，扩写正文：'
            "补充背景、方法细节、关键数据或临床意义，把英文写到 130~150 个单词、3~4 个自然段，"
            "不要删减已有信息，不要写成一段。输出格式：每段先整段英文，空一行，再这段的中文译文，段与段之间空一行。\n"
            '只输出 JSON：{"title": "英文标题", "content": "正文"}。'
        )
        rewrite_messages = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user},
            {"role": "assistant", "content": json.dumps({"title": title, "content": content}, ensure_ascii=False)},
            {"role": "user", "content": rewrite_user},
        ]
        obj = deepseek_chat(rewrite_messages)
        content = normalize_content(obj["content"])

    para_count, en_words = validate(content)
    return title, content, para_count, en_words, references


def save_txt(title, content):
    today = datetime.now(BEIJING).strftime("%Y-%m-%d")
    safe_title = re.sub(r'[\\/:*?"<>|]', "", title).strip()
    NEWS_DIR.mkdir(exist_ok=True)
    path = NEWS_DIR / f"{today} {safe_title}.txt"
    path.write_text(normalize_content(content) + "\n", encoding="utf-8")
    return path, safe_title


def english_paragraphs(content):
    return [" ".join(en for en, _ in para) for para in tts.parse_txt(content)]


class _Tee:
    """把输出同时写到控制台与日志文件。"""

    def __init__(self, *streams):
        self.streams = streams

    def write(self, text):
        for stream in self.streams:
            stream.write(text)
        return len(text)

    def flush(self):
        for stream in self.streams:
            stream.flush()


def main():
    parser = argparse.ArgumentParser(description="每日神经科学英语听力（本地）")
    parser.add_argument("--no-feishu", action="store_true", help="只做本地 txt + 音频，不推飞书文档")
    parser.add_argument("--no-tts", action="store_true", help="只生成 txt，不合成音频")
    args = parser.parse_args()

    load_env()
    log_dir = ROOT / "logs"
    log_dir.mkdir(exist_ok=True)
    log_file = open(
        log_dir / f"daily-{datetime.now(BEIJING).strftime('%Y-%m')}.log", "a", encoding="utf-8", buffering=1
    )
    sys.stdout = _Tee(sys.stdout, log_file)
    sys.stderr = _Tee(sys.stderr, log_file)
    stamp = datetime.now(BEIJING).strftime("%Y-%m-%d %H:%M:%S")
    print(f"===== {stamp} 开始 =====")

    print("[1/4] 抓取新闻 ...")
    items = fetch_news()
    if not items:
        print("没有抓到任何新闻，退出")
        sys.exit(1)
    print(f"      共 {len(items)} 条（最近 7 天）")

    print("[2/4] DeepSeek 选材 + 写稿 ...")
    reported = load_reported()
    print(f"      已报道清单 {len(reported)} 条")
    items = filter_reported(items, reported)
    title, content, para_count, en_words, references = call_deepseek(items, reported)
    print(f"      标题: {title}")
    print(f"      段数: {para_count} | 英文词数: {en_words}")
    for ref in references:
        print(f"      参考: {ref['title']} -> {ref['url']}")

    print("[3/4] 保存 txt ...")
    txt_path, safe_title = save_txt(title, content)
    record_source(txt_path, references[0]["url"] if references else "")
    print(f"      {txt_path}")

    mp3_path = None
    duration = None
    if not args.no_tts:
        print("[4/4] 合成音频 ...")
        asyncio.run(tts.main(txt_path))
        mp3_path = OUT_DIR / f"{safe_title}.mp3"
        if mp3_path.exists():
            duration = MP3(mp3_path).info.length
        lrc_path = OUT_DIR / f"{safe_title}.lrc"
    else:
        print("[4/4] 跳过音频")

    doc_url = ""
    if not args.no_feishu:
        app_id = os.environ.get("FEISHU_APP_ID", "")
        app_secret = os.environ.get("FEISHU_APP_SECRET", "")
        if not app_id or not app_secret:
            print("      跳过飞书推送：缺少 FEISHU_APP_ID / FEISHU_APP_SECRET")
        else:
            print("      推送飞书文档 ...")
            doc_url = feishu_doc.publish(
                title=title,
                paragraphs=english_paragraphs(content),
                app_id=app_id,
                app_secret=app_secret,
                references=references,
                folder_token=os.environ.get("FEISHU_FOLDER_TOKEN") or None,
                domain=os.environ.get("FEISHU_DOMAIN") or None,
            )
            print(f"      {doc_url}")

    print("===== 完成 =====")
    print(f"标题: {title}")
    print(f"txt: {txt_path}")
    if mp3_path:
        print(f"mp3: {mp3_path}")
        print(f"lrc: {lrc_path}")
        if duration:
            print(f"时长: {duration:.1f}s")
    if doc_url:
        print(f"飞书: {doc_url}")


if __name__ == "__main__":
    main()
