import asyncio
import pathlib
import re
import shutil
import subprocess
import sys

import edge_tts
from mutagen.mp3 import MP3

VOICE = "en-US-ChristopherNeural"
MIN_WPM = 120
MAX_WPM = 160
TARGET_WPM = 140
RATE = "-5%"

_DATE_PREFIX = re.compile(r"^\d{4}-\d{2}-\d{2}\s+")
OUT_SUBDIR = "神经科学脑机接口英语新闻"


_ABBR = re.compile(r"\b(?:U\.S|U\.K|e\.g|i\.e|etc|vs|Dr|Mr|Ms|St|Ph\.D|Fig|et al|No|approx|Inc|Ltd|Corp|Jr|Sr)\.", re.IGNORECASE)


def split_en_sentences(text):
    text = _ABBR.sub(lambda m: m.group(0).replace(".", "\u0000"), text)
    parts = re.split(r"(?<=[.!?])\s+", text)
    return [p.replace("\u0000", ".") for p in parts if p.strip()]


def split_zh_sentences(text):
    return [p for p in re.split(r"(?<=[。！？；])\s*", text) if p.strip()]


def _is_zh(text):
    return bool(re.search(r"[\u4e00-\u9fff]", text))


def _parse_numbered(text):
    # 新格式：每行「序号. 英文 || 中文」，段落用 ==== 分隔。=== 视作空行后按空行切段。
    text = re.sub(r"\n\s*=+\s*\n", "\n\n", text)
    paragraphs = []
    for block in re.split(r"\n\s*\n", text):
        pairs = []
        for raw in block.strip().split("\n"):
            ln = raw.strip()
            if not ln:
                continue
            # 去掉行首序号（"1." "2、" "3)" 等）
            ln = re.sub(r"^\s*\d+\s*[.、)）]\s*", "", ln)
            if "||" in ln:
                en, zh = ln.split("||", 1)
            elif "|" in ln:
                en, zh = ln.split("|", 1)
            else:
                en, zh = ln, ""
            en, zh = en.strip(), zh.strip()
            if en:
                pairs.append((en, zh))
        if pairs:
            paragraphs.append(pairs)
    return paragraphs


def _parse_by_language(text):
    # 兼容旧格式/模型漏格式：按语言逐行配对，不依赖段间空行。
    lines = [ln.strip() for ln in text.split("\n") if ln.strip()]
    chunks = []
    for ln in lines:
        kind = "zh" if _is_zh(ln) else "en"
        if chunks and chunks[-1][0] == kind:
            chunks[-1] = (kind, chunks[-1][1] + " " + ln)
        else:
            chunks.append((kind, ln))

    paragraphs = []
    i = 0
    while i < len(chunks):
        if chunks[i][0] != "en":
            i += 1
            continue
        en_text = chunks[i][1]
        zh_text = ""
        if i + 1 < len(chunks) and chunks[i + 1][0] == "zh":
            zh_text = chunks[i + 1][1]
            i += 2
        else:
            i += 1
        en_sents = split_en_sentences(en_text)
        zh_sents = split_zh_sentences(zh_text) if zh_text else []
        pairs = [
            (en_sents[j], zh_sents[j] if j < len(zh_sents) else "")
            for j in range(len(en_sents))
        ]
        if pairs:
            paragraphs.append(pairs)
    return paragraphs


def parse_txt(text):
    text = text.replace("\r\n", "\n").strip()
    if "||" in text:
        return _parse_numbered(text)
    return _parse_by_language(text)


def format_ts(seconds):
    total_cs = int(round(seconds * 100))
    mm = total_cs // 6000
    ss = (total_cs % 6000) // 100
    cs = total_cs % 100
    return f"[{mm:02d}:{ss:02d}.{cs:02d}]"


def format_srt_ts(seconds):
    ms = int(round(seconds * 1000))
    h = ms // 3600000
    m = (ms % 3600000) // 60000
    s = (ms % 60000) // 1000
    milli = ms % 1000
    return f"{h:02d}:{m:02d}:{s:02d},{milli:03d}"


def format_vtt_ts(seconds):
    ms = int(round(seconds * 1000))
    h = ms // 3600000
    m = (ms % 3600000) // 60000
    s = (ms % 60000) // 1000
    milli = ms % 1000
    return f"{h:02d}:{m:02d}:{s:02d}.{milli:03d}"


async def synthesize(text, voice, rate):
    communicate = edge_tts.Communicate(text, voice=voice, rate=rate)
    audio = bytearray()
    sentence_bounds = []
    word_bounds = []
    async for chunk in communicate.stream():
        if chunk["type"] == "audio":
            audio.extend(chunk["data"])
        elif chunk["type"] == "SentenceBoundary":
            sentence_bounds.append(chunk)
        elif chunk["type"] == "WordBoundary":
            word_bounds.append(chunk)
    return bytes(audio), sentence_bounds, word_bounds


def sentence_start_times(sentence_bounds, word_bounds, sentences):
    n = len(sentences)
    if sentence_bounds:
        starts = [cb["offset"] / 10_000_000 for cb in sentence_bounds]
    else:
        starts = []
        idx = 0
        for sent in sentences:
            if idx < len(word_bounds):
                starts.append(word_bounds[idx]["offset"] / 10_000_000)
            else:
                starts.append(starts[-1] if starts else 0.0)
            idx += len(sent.split())
    while len(starts) < n:
        starts.append(starts[-1] if starts else 0.0)
    return starts[:n]


def _fix_mp3_duration(path):
    """edge-tts 输出的 MP3 缺少时长元数据，用 ffmpeg 重编码为标准 CBR 以补全长时头。"""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("未找到 ffmpeg，无法修复 MP3 时长元数据")
    tmp = path.with_name(path.stem + ".reenc.mp3")
    subprocess.run(
        [
            ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
            "-i", str(path),
            "-acodec", "libmp3lame", "-ar", "44100", "-b:a", "128k",
            str(tmp),
        ],
        check=True,
    )
    tmp.replace(path)


async def main(path, base=None):
    txt = pathlib.Path(path)
    text = txt.read_text(encoding="utf-8")
    paragraphs = parse_txt(text)
    sentences = [en for para in paragraphs for en, _ in para]
    full_text = " ".join(sentences)
    total_words = sum(len(s.split()) for s in sentences)

    out_dir = txt.parent / OUT_SUBDIR
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = base or _DATE_PREFIX.sub("", txt.stem)
    mp3_path = out_dir / f"{stem}.mp3"
    lrc_path = out_dir / f"{stem}.lrc"
    srt_path = out_dir / f"{stem}.srt"
    vtt_path = out_dir / f"{stem}.vtt"

    rate = RATE
    for _ in range(3):
        audio, sentence_bounds, word_bounds = await synthesize(full_text, VOICE, rate)
        mp3_path.write_bytes(audio)
        duration = MP3(mp3_path).info.length
        wpm = total_words / (duration / 60)
        if MIN_WPM <= wpm <= MAX_WPM:
            break
        factor = TARGET_WPM / wpm
        pct = int(round((factor - 1) * 100))
        rate = f"{pct:+d}%"
    else:
        wpm = total_words / (duration / 60)

    _fix_mp3_duration(mp3_path)
    duration = MP3(mp3_path).info.length
    wpm = total_words / (duration / 60)

    starts = sentence_start_times(sentence_bounds, word_bounds, sentences)
    lrc_lines = []
    si = 0
    for para in paragraphs:
        for en, zh in para:
            lrc_lines.append(f"{format_ts(starts[si])}{en}")
            if zh:
                lrc_lines.append(zh)
            si += 1
        lrc_lines.append("")
    lrc_path.write_text("\n".join(lrc_lines).rstrip("\n") + "\n", encoding="utf-8")

    entries = [pair for para in paragraphs for pair in para]
    bounds = []
    for i, (en, zh) in enumerate(entries):
        start = starts[i]
        end = starts[i + 1] if i + 1 < len(starts) else duration
        if end - start < 0.5:
            end = start + 0.5
        bounds.append((start, end))

    srt_blocks = []
    vtt_lines = ["WEBVTT", ""]
    for i, ((en, zh), (start, end)) in enumerate(zip(entries, bounds)):
        body = f"{en}\n{zh}" if zh else en
        srt_blocks.append(f"{i + 1}\n{format_srt_ts(start)} --> {format_srt_ts(end)}\n{body}\n")
        vtt_lines.append(f"{format_vtt_ts(start)} --> {format_vtt_ts(end)}")
        vtt_lines.append(en)
        if zh:
            vtt_lines.append(zh)
        vtt_lines.append("")
    srt_path.write_text("\n".join(srt_blocks), encoding="utf-8")
    vtt_path.write_text("\n".join(vtt_lines), encoding="utf-8")

    print(f"MP3: {mp3_path}")
    print(f"LRC: {lrc_path}")
    print(f"SRT: {srt_path}")
    print(f"VTT: {vtt_path}")
    print(f"句数: {len(sentences)} | 段数: {len(paragraphs)}")
    print(f"词数: {total_words} | 时长: {duration:.1f}s | 语速: {wpm:.0f} wpm | 速率: {rate}")
    return mp3_path, lrc_path, srt_path, vtt_path


if __name__ == "__main__":
    args = [a for a in sys.argv[1:]]
    if not args:
        files = sorted(pathlib.Path(".").glob("*.txt"))
        if not files:
            print("没有找到 .txt 文件")
            sys.exit(1)
        path = files[-1]
    else:
        path = args[0]
    asyncio.run(main(path))