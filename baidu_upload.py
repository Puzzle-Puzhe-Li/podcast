"""百度网盘开放平台（xpan）上传工具。

把生成的 mp3 / lrc 上传到应用专属沙盒目录 /apps/<应用名>/，
供「每日英语听力」App 通过百度网盘导入。

用法:
    python baidu_upload.py <本地文件> <远程路径>

环境变量:
    BAIDU_ACCESS_TOKEN  当前 access_token
    BAIDU_REFRESH_TOKEN 长期 refresh_token
    BAIDU_APP_KEY       应用 AppKey
    BAIDU_SECRET_KEY    应用 SecretKey

远程路径示例: /apps/神经科学脑机接口英语新闻/daily.mp3
"""
import os
import sys

import requests

TOKEN_URL = "https://openapi.baidu.com/oauth/2.0/token"
UPLOAD_URL = "https://pan.baidu.com/rest/2.0/xpan/file"


def refresh_access_token():
    """用 refresh_token 换新的 access_token。"""
    resp = requests.get(
        TOKEN_URL,
        params={
            "grant_type": "refresh_token",
            "refresh_token": os.environ["BAIDU_REFRESH_TOKEN"],
            "client_id": os.environ["BAIDU_APP_KEY"],
            "client_secret": os.environ["BAIDU_SECRET_KEY"],
        },
        timeout=30,
    )
    data = resp.json()
    if "access_token" not in data:
        raise RuntimeError(f"刷新 token 失败: {data}")
    return data["access_token"]


def upload(local_path, remote_path):
    """上传单个文件到网盘指定路径（应用沙盒目录）。返回接口响应 JSON。"""
    token = os.environ.get("BAIDU_ACCESS_TOKEN", "")
    with open(local_path, "rb") as f:
        resp = requests.post(
            UPLOAD_URL,
            params={
                "method": "upload",
                "access_token": token,
                "path": remote_path,
            },
            files={"file": (os.path.basename(local_path), f)},
            timeout=180,
        )
    return resp.json()


if __name__ == "__main__":
    if len(sys.argv) != 3:
        print("用法: python baidu_upload.py <本地文件> <远程路径>")
        sys.exit(1)
    local, remote = sys.argv[1], sys.argv[2]
    print(upload(local, remote))