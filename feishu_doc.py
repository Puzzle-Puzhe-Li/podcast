"""飞书文档推送：用自建应用的 tenant_access_token 新建文档、写入段落、附参考链接并开放组织内可读。"""
import urllib.parse

import requests

BASE = "https://open.feishu.cn/open-apis"


def _headers(token):
    return {"Authorization": f"Bearer {token}", "Content-Type": "application/json; charset=utf-8"}


def _json(resp, action):
    try:
        data = resp.json()
    except ValueError:
        raise RuntimeError(f"{action} 失败: HTTP {resp.status_code} {resp.text[:300]}")
    if data.get("code") not in (0, None):
        log_id = (data.get("error") or {}).get("log_id", "")
        raise RuntimeError(
            f"{action} 失败: code={data.get('code')} msg={data.get('msg')} log_id={log_id}"
        )
    return data


def tenant_token(app_id, app_secret):
    resp = requests.post(
        f"{BASE}/auth/v3/tenant_access_token/internal",
        json={"app_id": app_id, "app_secret": app_secret},
        timeout=30,
    )
    data = _json(resp, "获取 tenant_access_token")
    return data["tenant_access_token"]


def create_document(token, title, folder_token=None):
    body = {"title": title}
    if folder_token:
        body["folder_token"] = folder_token
    resp = requests.post(f"{BASE}/docx/v1/documents", json=body, headers=_headers(token), timeout=30)
    data = _json(resp, "创建文档")
    return data["data"]["document"]["document_id"]


def _text_block(text):
    return {
        "block_type": 2,
        "text": {"elements": [{"text_run": {"content": text}}], "style": {}},
    }


def append_paragraphs(token, document_id, paragraphs):
    """把英文段落逐段写成正文文本块（每批最多 40 个块）。"""
    children = [_text_block(p) for p in paragraphs if p.strip()]
    for start in range(0, len(children), 40):
        batch = children[start:start + 40]
        resp = requests.post(
            f"{BASE}/docx/v1/documents/{document_id}/blocks/{document_id}/children",
            json={"children": batch},
            headers=_headers(token),
            timeout=30,
        )
        _json(resp, "写入文档正文")


def _link_block(index, title, url):
    """一条参考链接：序号+标题可点击，后面跟纯文本 URL 方便复制。"""
    return {
        "block_type": 2,
        "text": {
            "elements": [
                {
                    "text_run": {
                        "content": f"[{index}] {title}",
                        "text_element_style": {"link": {"url": urllib.parse.quote(url, safe="")}},
                    }
                },
                {"text_run": {"content": f" — {url}"}},
            ]
        },
    }


def append_references(token, document_id, references):
    """文末追加参考链接（最多 3 条），links 为 [{"title":..., "url":...}]。"""
    if not references:
        return
    blocks = [_text_block("References")]
    for i, ref in enumerate(references[:3], start=1):
        blocks.append(_link_block(i, ref["title"], ref["url"]))
    resp = requests.post(
        f"{BASE}/docx/v1/documents/{document_id}/blocks/{document_id}/children",
        json={"children": blocks},
        headers=_headers(token),
        timeout=30,
    )
    _json(resp, "写入参考链接")


def set_link_share(token, document_id):
    """设为「组织内获得链接的人可阅读」，便于本人在飞书里直接打开。"""
    body = {"link_share_entity": "tenant_readable"}
    last_error = None
    for doc_type in ("docx", "doc"):
        resp = requests.patch(
            f"{BASE}/drive/v2/permissions/{document_id}/public",
            params={"type": doc_type},
            json=body,
            headers=_headers(token),
            timeout=30,
        )
        try:
            _json(resp, "设置文档分享权限")
            return True
        except RuntimeError as e:
            last_error = e
    print(f"      [warn] {last_error}")
    return False


def publish(title, paragraphs, app_id, app_secret, references=None, folder_token=None, domain=None):
    token = tenant_token(app_id, app_secret)
    document_id = create_document(token, title, folder_token)
    append_paragraphs(token, document_id, paragraphs)
    append_references(token, document_id, references)
    set_link_share(token, document_id)
    host = domain or "feishu.cn"
    return f"https://{host}/docx/{document_id}"
