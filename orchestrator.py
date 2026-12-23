import asyncio
import html
import json
import os
import pathlib
import re
import sys
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone

import requests

import baidu_upload
import tts

BEIJING = timezone(timedelta(hours=8))
UA = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36",
    "Accept": "application/rss+xml, application/xml, text/xml, */*",
}

DEEPSEEK_KEY = os.environ.get("DEEPSEEK_API_KEY", "")
ALIYUN_REFRESH_TOKEN = os.environ.get("ALIYUN_REFRESH_TOKEN", "")
ALIYUN_CLIENT_ID = os.environ.get("ALIYUN_CLIENT_ID", "")
ALIYUN_CLIENT_SECRET = os.environ.get("ALIYUN_CLIENT_SECRET", "")

BAIDU_DIR = os.environ.get("BAIDU_DIR", "神经科学脑机接口英语新闻")
BAIDU_REMOTE_DIR = f"/apps/{BAIDU_DIR}"

RSS_FEEDS = [
    "https://news.google.com/rss/search?q=brain-computer+interface&hl=en-US&gl=US&ceid=US:en",
    "https://news.google.com/rss/search?q=neural+implant+OR+neuroprosthetics&hl=en-US&gl=US&ceid=US:en",
    "https://news.google.com/rss/search?q=motor+neuroscience+OR+neural+decoding+OR+spinal+cord+stimulation&hl=en-US&gl=US&ceid=US:en",
    "https://www.nature.com/nature.rss",
    "https://www.nature.com/neuro.rss",
    "https://www.science.org/rss/news_current.xml",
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

【工作流程（务必按顺序完成，不要跳过）】
1. 先写一篇完整的英文新闻稿：只用英文，120~210 个英文单词，约 3~4 个自然段。
2. 再把英文稿逐句翻译成中文，译文与英文句严格一一对应。
3. 最后按下述【输出格式】把中英文逐句对齐，组织成最终文本。

【篇幅与结构】
- 英文正文 120~210 词，目标约 160 词（约 60~80 秒）。这里的词数只统计英文单词，中文译文一律不计入。
- 约 3~4 个自然段，每段 2~4 句。
- 结构：开场引入 → 主体（背景、方法、关键发现）→ 意义与展望。

【输出格式（极其重要）】
- 每个自然段内，每行输出「一句英文 + 对应中文译文」，英文与中文之间用 `||` 分隔，行首用序号 `1.` `2.` `3.` … 标注，每个自然段都从 1 开始重新编号。
- 英文句与中文句必须逐句一一对应、序号一致：禁止把一句英文拆成多句中文，也禁止把多句英文合并成一句中文。
- 每句必须以清晰的句末标点结尾（英文 . ! ?，中文 。！？）。
- 每个自然段之间必须用单独一行 `====` 分隔，绝不能把所有句子写成一段。
- 不要写标题、日期、来源、生词表。

示例：
1. The FDA has just cleared a broader eligibility window. || 美国FDA刚刚放宽了入组窗口。
2. Until now, most studies enrolled patients late. || 到目前为止，大多数研究招募的都是晚期患者。

====

1. Why does timing matter so much? || 为什么时机如此重要？
2. Because a BCI is not a plug-and-play device. || 因为脑机接口不是即插即用的设备。

【最终输出】
只输出一个 JSON 对象：{"title": "英文标题", "content": "正文"}。content 就是最终的 .txt 正文，不要输出任何其他文字、不要用 markdown 代码块。"""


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


def fetch_news():
    items = []
    for url in RSS_FEEDS:
        try:
            resp = requests.get(url, headers=UA, timeout=30)
            resp.raise_for_status()
            root = ET.fromstring(resp.content)
            nodes = [e for e in root.iter() if _local(e.tag) in ("item", "entry")]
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
                desc = _text(node, "description") or _text(node, "summary") or _text(node, "content")
                desc = re.sub(r"<[^>]+>", " ", desc)
                desc = re.sub(r"\s+", " ", desc).strip()
                items.append({"title": title, "link": link, "date": date, "summary": desc[:500]})
        except Exception as e:
            print(f"[warn] 抓取失败 {url}: {e}")
    return items


def load_reported():
    """读取项目内历史 .txt 文件名，提取标题形成"已报道清单"，供 DeepSeek 判重。"""
    reported = []
    for p in pathlib.Path(".").glob("*.txt"):
        m = re.match(r"^\d{4}-\d{2}-\d{2}\s+(.+)$", p.stem)
        if m:
            reported.append(m.group(1).strip())
    return reported


def _deepseek_chat(messages):
    payload = {
        "model": "deepseek-chat",
        "messages": messages,
        "response_format": {"type": "json_object"},
        "temperature": 0.7,
    }
    headers = {"Authorization": f"Bearer {DEEPSEEK_KEY}", "Content-Type": "application/json"}
    resp = requests.post(
        "https://api.deepseek.com/chat/completions",
        json=payload, headers=headers, timeout=300,
    )
    resp.raise_for_status()
    content = resp.json()["choices"][0]["message"]["content"].strip()
    content = re.sub(r"^```(?:json)?\s*", "", content)
    content = re.sub(r"\s*```$", "", content)
    return json.loads(content)


def _validate(content):
    # 返回 (段落数, 英文词数)，中文译文不计入词数
    paragraphs = tts.parse_txt(content)
    en_words = sum(len(en.split()) for para in paragraphs for en, _ in para)
    return len(paragraphs), en_words


MIN_EN_WORDS = 100
MIN_PARAGRAPHS = 3


def call_deepseek(items, reported=None):
    news_text = "\n".join(
        f"- {it['title']} | {it['date']} | {it['summary']}"
        for it in items[:40]
    )
    dedup_block = ""
    if reported:
        listed = "\n".join(f"- {t}" for t in reported)
        dedup_block = (
            "\n\n【已报道清单】以下是过去已经生成过的新闻标题，"
            "请务必选择与其不重复的新主题：\n"
            f"{listed}"
        )
    user = (
        "以下是最近从期刊抓取的神经科学新闻条目（标题 | 日期 | 摘要）：\n"
        f"{news_text}{dedup_block}\n\n"
        "请从中选 1 条最值得写的新闻（须在最近 7 天内、且不与已报道清单重复），"
        "按系统提示的规范写稿，并以 JSON 输出："
        '{"title": "英文标题", "content": "正文"}。'
    )
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": user},
    ]
    obj = _deepseek_chat(messages)
    title = obj["title"].strip()
    content = obj["content"].strip()

    # 词数/段数不达标时，保持同一标题、同一新闻，只让 DeepSeek 改稿（不重新选材，避免触发查重）
    for attempt in range(2):
        para_count, en_words = _validate(content)
        if en_words >= MIN_EN_WORDS and para_count >= MIN_PARAGRAPHS:
            break
        print(f"      词数 {en_words}/段数 {para_count} 不达标，第 {attempt + 1} 次改稿 ...")
        rewrite_user = (
            f"上一稿英文只有 {en_words} 个单词（要求 120~210，中文不计入），"
            f"且只有 {para_count} 个自然段（要求 3~4 段）。\n"
            f'请保持【同一篇新闻】和【同一个标题 "{title}"】不变，只重新写正文：'
            "正文必须达到 120~210 个英文单词，约 3~4 个自然段，并严格按系统提示的格式输出"
            "（每行 `序号. 英文 || 中文`，段间单独一行 `====`）。\n"
            '只输出 JSON：{"title": "英文标题", "content": "正文"}。'
        )
        messages.append({"role": "assistant", "content": json.dumps({"title": title, "content": content}, ensure_ascii=False)})
        messages.append({"role": "user", "content": rewrite_user})
        obj = _deepseek_chat(messages)
        content = obj["content"].strip()
    else:
        para_count, en_words = _validate(content)
        print(f"      [warn] 改稿后仍不达标：词数 {en_words}/段数 {para_count}，继续使用")

    return title, content


def save_txt(title, content):
    today = datetime.now(BEIJING).strftime("%Y-%m-%d")
    safe_title = re.sub(r'[\\/:*?"<>|]', "", title).strip()
    path = pathlib.Path(f"{today} {safe_title}.txt")
    path.write_text(content.replace("\r\n", "\n").strip() + "\n", encoding="utf-8")
    return path, safe_title


async def build_media(txt_path, base):
    return await tts.main(str(txt_path), base)


def build_site(txt_path, title, media):
    mp3, lrc, srt, vtt = media
    site = pathlib.Path("site")
    site.mkdir(exist_ok=True)
    (site / "daily.txt").write_bytes(txt_path.read_bytes())
    for ext, src in ((".mp3", mp3), (".lrc", lrc), (".srt", srt), (".vtt", vtt)):
        if src and src.exists():
            (site / f"daily{ext}").write_bytes(src.read_bytes())

    css = (
        "body{font-family:-apple-system,'PingFang SC','Segoe UI',sans-serif;max-width:720px;"
        "margin:0 auto;padding:24px;line-height:1.8;color:#1a1a1a}"
        "h1{font-size:1.5em;margin-bottom:4px}.meta{color:#888;font-size:.9em}"
        "audio{width:100%;margin:16px 0}.en{font-size:1.05em}.zh{color:#555;font-size:.95em}"
        ".dl a{color:#2a7ae2}"
    )
    text = txt_path.read_text(encoding="utf-8")
    paras = []
    for para in tts.parse_txt(text):
        en_text = " ".join(en for en, _ in para)
        zh_text = " ".join(zh for _, zh in para if zh)
        paras.append(f'<p class="en">{html.escape(en_text)}</p>')
        if zh_text:
            paras.append(f'<p class="zh">{html.escape(zh_text)}</p>')
    date = datetime.now(BEIJING).strftime("%Y-%m-%d")
    doc = (
        "<!DOCTYPE html>\n<html lang=\"zh-CN\">\n<head>\n"
        "<meta charset=\"utf-8\">\n"
        "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">\n"
        f"<title>{html.escape(title)}</title>\n<style>{css}</style>\n"
        "</head>\n<body>\n<article>\n"
        f"<h1>{html.escape(title)}</h1>\n"
        f"<p class=\"meta\">{date} · 每日神经科学英语听力</p>\n"
        "<audio controls preload=\"none\" src=\"daily.mp3\">\n"
        "<track kind=\"subtitles\" src=\"daily.vtt\" srclang=\"en\" label=\"English\" default>\n"
        "</audio>\n"
        "<p class=\"dl\"><a href=\"daily.mp3\">下载 MP3</a> · <a href=\"daily.srt\">SRT 字幕</a> · <a href=\"daily.vtt\">VTT 字幕</a> · <a href=\"daily.lrc\">LRC 歌词</a> · <a href=\"daily.txt\">文本</a></p>\n"
        + "\n".join(paras) + "\n</article>\n</body>\n</html>\n"
    )
    (site / "index.html").write_text(doc, encoding="utf-8")
    return site


def aliyun_access_token():
    body = {"grant_type": "refresh_token", "refresh_token": ALIYUN_REFRESH_TOKEN}
    if ALIYUN_CLIENT_ID:
        body["client_id"] = ALIYUN_CLIENT_ID
    if ALIYUN_CLIENT_SECRET:
        body["client_secret"] = ALIYUN_CLIENT_SECRET
    resp = requests.post(
        "https://openapi.alipan.com/oauth/access_token",
        json=body, headers=UA, timeout=30,
    )
    resp.raise_for_status()
    return resp.json()["access_token"]


def aliyun_drive_id(token):
    resp = requests.post(
        "https://openapi.alipan.com/adrive/v1.0/user/getDriveInfo",
        json={}, headers={"Authorization": f"Bearer {token}", **UA}, timeout=30,
    )
    resp.raise_for_status()
    return resp.json()["default_drive_id"]


def aliyun_upload(token, drive_id, local_path):
    size = local_path.stat().st_size
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    create = requests.post(
        "https://openapi.alipan.com/adrive/v1.0/openFile/create",
        json={
            "drive_id": drive_id,
            "parent_file_id": "root",
            "name": local_path.name,
            "type": "file",
            "check_name_mode": "auto_rename",
            "size": size,
            "part_info_list": [{"part_number": 1}],
        },
        headers=headers, timeout=30,
    )
    create.raise_for_status()
    data = create.json()
    if data.get("rapid_upload"):
        return data
    upload_url = data["part_info_list"][0]["upload_url"]
    with open(local_path, "rb") as f:
        put = requests.put(upload_url, data=f.read(), timeout=120)
        put.raise_for_status()
    complete = requests.post(
        "https://openapi.alipan.com/adrive/v1.0/openFile/complete",
        json={"drive_id": drive_id, "file_id": data["file_id"], "upload_id": data["upload_id"]},
        headers=headers, timeout=30,
    )
    complete.raise_for_status()
    return complete.json()


def github_upload(assets):
    token = os.environ.get("GITHUB_TOKEN", "")
    repo = os.environ.get("GITHUB_REPOSITORY", "")
    headers = {
        "Authorization": f"token {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    tag = f"daily-{datetime.now(BEIJING).strftime('%Y-%m-%d')}"
    base = f"https://api.github.com/repos/{repo}"
    r = requests.get(f"{base}/releases/tags/{tag}", headers=headers, timeout=30)
    if r.status_code == 200:
        release_id = r.json()["id"]
    else:
        r = requests.post(
            f"{base}/releases",
            headers=headers,
            json={
                "tag_name": tag,
                "name": f"{datetime.now(BEIJING).strftime('%Y-%m-%d')} 每日神经科学听力",
                "body": "由 GitHub Actions 每日自动生成",
                "draft": False,
                "prerelease": False,
            },
            timeout=30,
        )
        r.raise_for_status()
        release_id = r.json()["id"]

    existing = requests.get(f"{base}/releases/{release_id}/assets", headers=headers, timeout=30)
    existing.raise_for_status()
    by_name = {a["name"]: a["id"] for a in existing.json()}
    for name, data in assets:
        if name in by_name:
            requests.delete(
                f"{base}/releases/assets/{by_name[name]}", headers=headers, timeout=30
            ).raise_for_status()
        up = requests.post(
            f"https://uploads.github.com/repos/{repo}/releases/{release_id}/assets",
            params={"name": name},
            headers={**headers, "Content-Type": "application/octet-stream"},
            data=data,
            timeout=120,
        )
        up.raise_for_status()
        print(f"      已上传 {name}")

    print(f"      mp3 直链: https://github.com/{repo}/releases/download/{tag}/daily.mp3")


def main():
    storage = os.environ.get("STORAGE", "").strip().lower()

    if not DEEPSEEK_KEY:
        print("缺少环境变量：DEEPSEEK_API_KEY")
        sys.exit(1)
    if storage == "aliyun" and not ALIYUN_REFRESH_TOKEN:
        print("STORAGE=aliyun 但缺少 ALIYUN_REFRESH_TOKEN")
        sys.exit(1)
    if storage == "github" and (not os.environ.get("GITHUB_TOKEN") or not os.environ.get("GITHUB_REPOSITORY")):
        print("STORAGE=github 但缺少 GITHUB_TOKEN / GITHUB_REPOSITORY")
        sys.exit(1)
    if storage == "baidu" and (not os.environ.get("BAIDU_REFRESH_TOKEN") or not os.environ.get("BAIDU_APP_KEY") or not os.environ.get("BAIDU_SECRET_KEY")):
        print("STORAGE=baidu 但缺少 BAIDU_REFRESH_TOKEN / BAIDU_APP_KEY / BAIDU_SECRET_KEY")
        sys.exit(1)

    print("[1/4] 抓取新闻 ...")
    items = fetch_news()
    if not items:
        print("没有抓到任何新闻，退出")
        sys.exit(1)
    print(f"      抓到 {len(items)} 条")

    print("[2/4] DeepSeek 选材 + 写稿 ...")
    reported = load_reported()
    if reported:
        print(f"      已报道清单 {len(reported)} 条")
    title, content = call_deepseek(items, reported)
    print(f"      标题: {title}")

    print("[3/4] 保存 txt ...")
    txt_path, safe_title = save_txt(title, content)
    print(f"      {txt_path}")

    print("[4/4] 合成音频 + 生成字幕 ...")
    media = asyncio.run(build_media(txt_path, safe_title))
    mp3, lrc, srt, vtt = media
    print(f"      {mp3}")
    print(f"      {lrc}")

    if storage == "aliyun":
        print("[5/5] 上传到阿里云盘 ...")
        token = aliyun_access_token()
        drive_id = aliyun_drive_id(token)
        for f in (txt_path, mp3, lrc):
            aliyun_upload(token, drive_id, f)
            print(f"      已上传 {f.name}")
    elif storage == "github":
        print("[5/5] 生成网页 + 上传 Releases ...")
        build_site(txt_path, title, media)
        github_upload([("daily.mp3", mp3.read_bytes()), ("daily.txt", txt_path.read_bytes())])
        owner, _, name = os.environ.get("GITHUB_REPOSITORY", "").partition("/")
        print(f"      网页链接: https://{owner}.github.io/{name}/")
        print(f"      mp3 直链: https://{owner}.github.io/{name}/daily.mp3")
    elif storage == "baidu":
        print("[5/5] 上传到百度网盘 ...")
        # 优先用已有的 access_token（有效期 30 天），避免每次运行都刷新把 refresh_token 用掉
        if not os.environ.get("BAIDU_ACCESS_TOKEN"):
            os.environ["BAIDU_ACCESS_TOKEN"] = baidu_upload.refresh_access_token()
        for f in (mp3, lrc):
            remote = f"{BAIDU_REMOTE_DIR}/{f.name}"
            resp = baidu_upload.upload(str(f), remote)
            # access_token 过期时刷新一次后重试
            if resp.get("error_code"):
                os.environ["BAIDU_ACCESS_TOKEN"] = baidu_upload.refresh_access_token()
                resp = baidu_upload.upload(str(f), remote)
            if resp.get("error_code"):
                print(f"      上传失败 {f.name}: {resp}")
                sys.exit(1)
            print(f"      已上传 {f.name} -> {remote}")
    else:
        print("[5/5] 本地模式：跳过上传")

    print("完成 ✅")


if __name__ == "__main__":
    main()