"""带超时、重试与错误分类的 JSON HTTP 客户端（仅标准库）。

浏览器（Pyodide / WebAssembly）里 ``urllib`` 没有 socket 可用，改走同步 XHR；
其余环境仍用 ``urllib.request``，行为与之前完全一致。
"""

import json
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from .config import Settings
from .errors import ApiError, NetworkError


def in_browser():
    """是否运行在 Pyodide（WebAssembly）环境里。"""
    return sys.platform == "emscripten"


def _fetch_text(full_url, settings):
    """取回响应文本：浏览器走 XHR，其他环境走 urllib。"""
    if in_browser():
        from pyodide.http import open_url  # 仅浏览器环境存在

        try:
            response = open_url(full_url)
            raw = response.read()
        except Exception as exc:  # JsException 不是 OSError，只能宽捕获
            raise NetworkError(f"浏览器请求失败: {exc}") from exc
        return raw.decode("utf-8") if isinstance(raw, bytes) else raw

    request = Request(full_url, headers={
        "User-Agent": settings.user_agent,
        "Accept": "*/*",
    })
    with urlopen(request, timeout=settings.timeout) as response:
        return response.read().decode("utf-8")


def _request(url, params, settings=None, parse=None, sleep=time.sleep):
    """GET 一次并交给 ``parse`` 处理，统一处理重试与错误分类。

    - 4xx（除 408/429）视为不可重试的 ApiError；
    - 5xx、超时、连接失败按 settings.retries 指数退避重试；
    - JSON 接口里的业务 error 字段直接转为 ApiError。
    """
    settings = settings or Settings()
    full_url = f"{url}?{urlencode(params, doseq=True)}"
    last_error = None

    for attempt in range(settings.retries + 1):
        try:
            raw = _fetch_text(full_url, settings)
            return parse(raw)
        except HTTPError as exc:
            if 400 <= exc.code < 500 and exc.code not in (408, 429):
                raise ApiError(f"接口返回 HTTP {exc.code} {exc.reason}") from exc
            last_error = NetworkError(f"接口返回 HTTP {exc.code} {exc.reason}")
        except NetworkError as exc:
            last_error = exc
        except (URLError, TimeoutError, OSError) as exc:
            reason = getattr(exc, "reason", exc)
            last_error = NetworkError(f"网络请求失败: {reason}")
        except ValueError as exc:
            raise ApiError("接口返回内容不是合法 JSON") from exc

        if attempt < settings.retries:
            sleep(settings.backoff * (2 ** attempt))

    raise last_error or NetworkError("网络请求失败")


def _parse_json(raw):
    data = json.loads(raw)
    if isinstance(data, dict) and data.get("error"):
        raise ApiError(str(data.get("reason") or "接口返回业务错误"))
    return data


def get_json(url, params, settings=None, sleep=time.sleep):
    """GET 一个返回 JSON 的接口。"""
    return _request(url, params, settings, _parse_json, sleep)


def get_text(url, params, settings=None, sleep=time.sleep):
    """GET 一个返回纯文本（如 CSV）的接口。"""
    return _request(url, params, settings, lambda raw: raw, sleep)


def get_tail(url, nbytes, settings=None):
    """只取文件末尾 ``nbytes`` 字节（HTTP Range），用于全历史的大文件。

    GHCN 单站 CSV 含全部年份，整份几 MB；只要最近十来年时，尾段请求能把流量
    压到十分之一。返回的文本可能从半行开始，调用方应丢掉第一行。
    """
    settings = settings or Settings()
    header = f"bytes=-{int(nbytes)}"

    if in_browser():
        from js import XMLHttpRequest  # Pyodide 里同步请求只能这么发

        request = XMLHttpRequest.new()
        request.open("GET", url, False)
        request.setRequestHeader("Range", header)
        request.send()
        if request.status not in (200, 206):
            raise NetworkError(f"镜像请求失败: HTTP {request.status}")
        return request.responseText

    request = Request(url, headers={
        "User-Agent": settings.user_agent,
        "Range": header,
    })
    try:
        with urlopen(request, timeout=settings.timeout) as response:
            return response.read().decode("utf-8")
    except (HTTPError, URLError, TimeoutError, OSError) as exc:
        reason = getattr(exc, "reason", exc)
        raise NetworkError(f"镜像请求失败: {reason}") from exc
