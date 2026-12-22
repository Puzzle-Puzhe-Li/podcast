import asyncio
import pathlib
import re
import sys
import zipfile

import edge_tts
from mutagen.mp3 import MP3

VOICE = "en-US-ChristopherNeural"
MIN_WPM = 120
MAX_WPM = 160
TARGET_WPM = 140
RATE = "-5%"


_ABBR = re.compile(r"\b(?:U\.S|U\.K|e\.g|i\.e|etc|vs|Dr|Mr|Ms|St|Ph\.D|Fig|et al|No|approx|Inc|Ltd|Corp|Jr|Sr)\.", re.IGNORECASE)


def split_en_sentences(text):
    text = _ABBR.sub(lambda m: m.group(0).replace(".", "\u0000"), text)
    parts = re.split(r"(?<=[.!?])\s+", text)
    return [p.replace("\u0000", ".") for p in parts if p.strip()]


def split_zh_sentences(text):
    return [p for p in re.split(r"(?<=[。！？；])\s*", text) if p.strip()]


def parse_txt(text):
    text = text.replace("\r\n", "\n").strip()
    blocks = [b.strip() for b in re.split(r"\n\s*\n", text) if b.strip()]
    paragraphs = []
    for i in range(0, len(blocks), 2):
        en_block = blocks[i]
        zh_block = blocks[i + 1] if i + 1 < len(blocks) else ""
        en_sents = split_en_sentences(en_block)
        zh_sents = split_zh_sentences(zh_block)
        pairs = [
            (en_sents[j], zh_sents[j] if j < len(zh_sents) else "")
            for j in range(len(en_sents))
        ]
        if pairs:
            paragraphs.append(pairs)
    return paragraphs


def format_ts(seconds):
    total_cs = int(round(seconds * 100))
    mm = total_cs // 6000
    ss = (total_cs % 6000) // 100
    cs = total_cs % 100
    return f"[{mm:02d}:{ss:02d}.{cs:02d}]"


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


async def main(path):
    txt = pathlib.Path(path)
    text = txt.read_text(encoding="utf-8")
    paragraphs = parse_txt(text)
    sentences = [en for para in paragraphs for en, _ in para]
    full_text = " ".join(sentences)
    total_words = sum(len(s.split()) for s in sentences)

    rate = RATE
    for _ in range(3):
        audio, sentence_bounds, word_bounds = await synthesize(full_text, VOICE, rate)
        mp3_path = txt.with_suffix(".mp3")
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

    starts = sentence_start_times(sentence_bounds, word_bounds, sentences)
    lrc_lines = []
    si = 0
    for para in paragraphs:
        for en, zh in para:
            lrc_lines.append(f"{format_ts(starts[si])}{en}")
            lrc_lines.append(zh)
            si += 1
        lrc_lines.append("")
    lrc_path = txt.with_suffix(".lrc")
    lrc_path.write_text("\n".join(lrc_lines).rstrip("\n") + "\n", encoding="utf-8")

    zip_path = txt.with_suffix(".zip")
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.write(mp3_path, mp3_path.name)
        zf.write(lrc_path, lrc_path.name)

    mp3_path.unlink(missing_ok=True)
    lrc_path.unlink(missing_ok=True)

    print(f"ZIP: {zip_path}")
    print(f"句数: {len(sentences)} | 段数: {len(paragraphs)}")
    print(f"词数: {total_words} | 时长: {duration:.1f}s | 语速: {wpm:.0f} wpm | 速率: {rate}")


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