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

    try:
        request = Request(full_url, headers={
            "User-Agent": settings.user_agent,
            "Accept": "*/*",
        })
    except ValueError as exc:
        # 相对地址在 CPython 的 urllib 里到这里才报错（浏览器里相对地址是合法的）
        raise NetworkError(f"请求地址不合法（需要完整 URL）：{full_url}") from exc
    with urlopen(request, timeout=settings.timeout) as response:
        return response.read().decode("utf-8")


def _proxy_target(url, settings):
    """直连地址 → 同源转发地址（``/api/om/archive`` 或 ``/api/om/geocode``）。

    没配转发（默认）或不认识的地址返回 None，行为与没有转发时完全一致。
    """
    base = (settings.proxy_base or "").rstrip("/")
    if not base:
        return None
    name = {settings.geocode_url: "geocode", settings.archive_url: "archive"}.get(url)
    if name is None:
        return None
    return f"{base}/{name}"


def _fetch_once(full_url, parse, is_proxy, settings, sleep):
    """对一个候选地址按 ``settings.retries`` 重试。

    返回 ``(解析结果, None)`` 或 ``(None, 最后一次错误)``；4xx 等"链路已通"的错误
    直接抛 ApiError，不再重试，也不换通道。
    """
    error = None
    for attempt in range(settings.retries + 1):
        try:
            raw = _fetch_text(full_url, settings)
            return parse(raw), None
        except ApiError:
            # 上游业务错误（JSON error 字段）：接口已经回话了，换通道没有意义
            raise
        except HTTPError as exc:
            if 400 <= exc.code < 500 and exc.code not in (408, 429):
                # 转发路由本身没部署（本地 serve_web.py、静态托管）时是 404/405：
                # 这不是接口错误，只是这条通道不可用，交回上层去试直连。
                if is_proxy and exc.code in (404, 405):
                    return None, NetworkError(f"同源转发不可用（HTTP {exc.code}）")
                raise ApiError(f"接口返回 HTTP {exc.code} {exc.reason}") from exc
            error = NetworkError(f"接口返回 HTTP {exc.code} {exc.reason}")
        except NetworkError as exc:
            error = exc
        except ValueError:
            # 200 但不是 JSON：多半被校园网认证页/网关劫持了，直连时值得再试转发
            return None, ApiError("接口返回内容不是合法 JSON")
        except (URLError, TimeoutError, OSError) as exc:
            reason = getattr(exc, "reason", exc)
            error = NetworkError(f"网络请求失败: {reason}")
        if attempt < settings.retries:
            sleep(settings.backoff * (2 ** attempt))
    return None, error


def _request(url, params, settings=None, parse=None, sleep=time.sleep):
    """GET 一次并交给 ``parse`` 处理，统一处理重试与错误分类。

    - 4xx（除 408/429）视为不可重试的 ApiError；
    - 5xx、超时、连接失败按 settings.retries 指数退避重试；
    - JSON 接口里的业务 error 字段直接转为 ApiError；
    - 配了 ``proxy_base`` 时有两个候选通道：直连 Open-Meteo 与本站同源转发
      ``/api/om/...``。``proxy_first=False``（默认）先直连、失败再转发；``True``
      则相反（浏览器探测到直连不通时由桥接置位）。两条都不通时，错误信息里两条
      通道的原因都会写出来，便于现场判断。
    """
    settings = settings or Settings()
    query = urlencode(params, doseq=True)
    direct_url = f"{url}?{query}"
    proxy = _proxy_target(url, settings)

    candidates = [("direct", direct_url)]
    if proxy is not None:
        proxy_url = f"{proxy}?{query}"
        candidates = ([("proxy", proxy_url), ("direct", direct_url)]
                      if settings.proxy_first else [("direct", direct_url), ("proxy", proxy_url)])

    errors = {}
    for kind, full_url in candidates:
        value, error = _fetch_once(full_url, parse, kind == "proxy", settings, sleep)
        if error is None:
            return value
        errors[kind] = error

    direct_error = errors.get("direct")
    proxy_error = errors.get("proxy")
    if direct_error is not None and proxy_error is not None:
        raise type(direct_error)(f"{direct_error}（同源转发同样失败：{proxy_error}）")
    raise direct_error or proxy_error or NetworkError("网络请求失败")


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
