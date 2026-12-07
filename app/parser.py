"""HelloTik 无水印解析引擎（纯 Python 移植自 Rust 版本）。

完整复刻：
  - 请求信封 AES-256-GCM 加密（SHA256(ticket:seed) 派生密钥）
  - 响应 AES-256-CBC 解密（字符置换 + 8 字符分块反转 + XOR 90 + Base64）
  - more-size 端点换取 4K/原画直链，含 token 过期重试与降级提示

传输层强制 HTTP/1.1：上游 CDN 在 h2 ALPN 下会对 POST 直接断连。
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
from typing import Any

import httpx
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives import padding

HELLOTIK_FIXED_KEY = b"93838338562359368888868323563256"
CUSTOM_MAP_FROM = "ZYXABCDEFGHIJKLMNOPQRSTUVWzyxabcdefghijklmnopqrstuvw9876543210-_"
CUSTOM_MAP_TO = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/"
_SUB_TABLE = {ord(f): ord(t) for f, t in zip(CUSTOM_MAP_FROM, CUSTOM_MAP_TO)}

ORIGINAL_MIN_BR_KBPS = 20_000
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")


def _custom_substitute(text: str) -> str:
    return text.translate(_SUB_TABLE)


def _reverse_chunks(text: str, size: int = 8) -> str:
    return "".join(text[i:i + size][::-1] for i in range(0, len(text), size))


def _xor90(text: str) -> str:
    # Rust 原实现按字节 XOR 后转 char；此处数据均为 ASCII 可打印字符，逐字符等价
    return "".join(chr(ord(c) ^ 90) for c in text)


def _aes_cbc_decrypt(cipher_bytes: bytes, iv: bytes, key: bytes) -> bytes:
    if len(iv) != 16:
        raise ValueError(f"Invalid IV length: expected 16, got {len(iv)}")
    decryptor = Cipher(algorithms.AES(key), modes.CBC(iv)).decryptor()
    padded = decryptor.update(cipher_bytes) + decryptor.finalize()
    unpadder = padding.PKCS7(128).unpadder()
    return unpadder.update(padded) + unpadder.finalize()


def decrypt_hellotik_payload(enc_data: str, enc_key: str) -> dict[str, Any]:
    c1 = base64.b64decode(enc_data)
    i1 = base64.b64decode(enc_key)
    c2 = _xor90("".join(chr(b) for b in c1))
    i2 = _xor90("".join(chr(b) for b in i1))
    c4 = _custom_substitute(_reverse_chunks(c2))
    i4 = _custom_substitute(_reverse_chunks(i2))
    cipher_bytes = base64.b64decode(c4)
    iv = base64.b64decode(i4)
    plain = _aes_cbc_decrypt(cipher_bytes, iv, HELLOTIK_FIXED_KEY)
    return json.loads(plain.decode("utf-8"))


def decrypt_more_size_response(enc_data: str, enc_iv: str, token: str) -> dict[str, Any]:
    c4 = _custom_substitute(_reverse_chunks(_xor90(enc_data)))
    i4 = _custom_substitute(_reverse_chunks(_xor90(enc_iv)))
    cipher_bytes = base64.b64decode(c4)
    iv = base64.b64decode(i4)
    key = hashlib.sha256(token.encode("utf-8")).digest()
    plain = _aes_cbc_decrypt(cipher_bytes, iv, key)
    return json.loads(plain.decode("utf-8"))


def get_platform_and_path(raw: str) -> tuple[str, str]:
    if "douyin.com" in raw or "iesdouyin" in raw:
        return "douyin", "/zh/douyin"
    if "tiktok.com" in raw:
        return "tiktok", "/zh"
    if "xiaohongshu.com" in raw or "xhslink.com" in raw:
        return "rednote", "/zh/rednote"
    if "kuaishou.com" in raw or "kwai" in raw:
        return "kuaishou", "/zh/kuaishou"
    if "bilibili.com" in raw or "b23.tv" in raw:
        return "bilibili", "/zh"
    return "other", "/zh"


def extract_br(url: str) -> int | None:
    m = re.search(r"[?&]br=(\d+)", url)
    return int(m.group(1)) if m else None


def infer_height_from_br(br: int | None, is_original: bool = False) -> int:
    if is_original:
        return 2160
    if br is None:
        return 2160
    if br >= 5000:
        return 2160
    if br >= 3000:
        return 1440
    if br >= 2000:
        return 1080
    if br >= 1000:
        return 720
    return 540


def quality_label(height: int, is_original: bool) -> str:
    if height >= 2160:
        return "4K 原画" if is_original else "4K"
    if height >= 1440:
        return "2K"
    if height >= 1080:
        return "1080p"
    if height >= 720:
        return "720p"
    if height >= 540:
        return "540p"
    return f"{height}p"


def is_original_label(label: str) -> bool:
    return "原画" in label


def quality_label_height(label: str) -> int:
    mapping = {"4K 原画": 2160, "4K": 2160, "原画": 2160, "2K": 1440,
               "1080p": 1080, "720p": 720, "540p": 540}
    if label in mapping:
        return mapping[label]
    stripped = label.removesuffix("p")
    return int(stripped) if stripped.isdigit() else 0


QUALITY_RANK = {"4K 原画": 0, "原画": 0, "4K": 1, "2K": 2,
                "1080p": 3, "720p": 4, "540p": 5}


def sort_quality(items: list[dict[str, Any]]) -> None:
    items.sort(key=lambda q: (QUALITY_RANK.get(q["type"], 6), -(q.get("size") or 0)))


def _headers_for(page_path: str) -> dict[str, str]:
    return {
        "User-Agent": UA,
        "Content-Type": "application/json",
        "Origin": "https://www.hellotik.app",
        "Referer": f"https://www.hellotik.app{page_path}",
        # 上游对 Accept-Encoding 无特殊要求，显式关闭避免 httpx 自动声明 br/zstd
        "Accept-Encoding": "gzip, deflate",
    }


def _base_payload(raw: str, page_path: str) -> dict[str, Any]:
    uwx_id = "uwxs_" + os.urandom(6).hex()[:12]
    return {
        "requestURL": raw.strip(),
        "isMobile": "false",
        "isoCode": "Other",
        "adType": "adsense",
        "uwx_id": uwx_id,
        "successCount": "0",
        "totalSuccessCount": "1",
        "firstSuccessDate": "2026-08-31",
        "geoipIp": "",
        "pagePath": page_path,
        "externalRequestId": str(__import__("uuid").uuid4()),
        "browserQuota": {"rewardRequired": False, "dailyUsed": 0,
                         "dailyLimit": 10, "totalSuccessCount": 1},
        "request_url": raw.strip(),
        "page_path": page_path,
    }


def run_parse_chain(client: httpx.Client, raw: str, page_path: str) -> dict[str, Any]:
    """鉴权 → Gate → AES-GCM 信封 → parse → 解密"""
    headers = _headers_for(page_path)
    body = _base_payload(raw, page_path)

    ent_res = client.post("https://www.hellotik.app/api/parse-entitlement-status",
                          headers=headers, json=body)
    ent = ent_res.json()
    quote_token = ent.get("quoteToken")
    if not quote_token:
        msg = (ent.get("data") or {}).get("quoteMessageZh")
        raise RuntimeError(f"解析权限限制: {msg}" if msg else
                           ent.get("error") or ent.get("message") or "获取解析凭证失败")

    gate_res = client.post("https://www.hellotik.app/api/gate-e5eea8",
                           headers=headers,
                           json={"requestURL": raw.strip(), "isBatch": False, "mode": "single"})
    ticket = gate_res.json().get("tk_e5eea8")
    seed = gate_res.json().get("sd_e5eea8")
    if not ticket or not seed:
        raise RuntimeError("Missing ticket/seed from gate auth")

    # 保留 gate 下发的会话 cookie（Rust 版本从 Set-Cookie 中提取并透传）
    set_cookie = gate_res.headers.get("set-cookie")
    if set_cookie:
        headers["Cookie"] = set_cookie.split(";", 1)[0]

    derived_key = hashlib.sha256(f"{ticket}:{seed}".encode()).digest()
    nonce = os.urandom(12)
    payload = dict(body)
    payload["quoteToken"] = quote_token
    payload["qualityTier"] = "hd"
    ciphertext = AESGCM(derived_key).encrypt(nonce, json.dumps(payload).encode(), None)

    parse_res = client.post("https://www.hellotik.app/api/parse", headers=headers, json={
        "tk_e5eea8": ticket,
        "pl_e5eea8": base64.b64encode(ciphertext).decode(),
        "iv_e5eea8": base64.b64encode(nonce).decode(),
        "vr_e5eea8": 1,
    })
    result = parse_res.json()
    if result.get("status") != 0:
        raise RuntimeError(result.get("error") or "解析失败，平台可能限制了该链接或需要验证")

    if result.get("encrypt") is True:
        return decrypt_hellotik_payload(result["data"], result["key"])
    data = result.get("data")
    if not isinstance(data, dict):
        raise RuntimeError("Data field is empty")
    return data


def request_more_size(client: httpx.Client, raw: str, token: str,
                      page_path: str) -> list[tuple[int, bool, dict[str, Any]]]:
    headers = _headers_for(page_path)
    headers["X-More-Size-Token"] = token
    res = client.post("https://www.hellotik.app/api/more-size",
                      headers=headers, json={"input": raw})

    body = res.text
    if not res.is_success:
        raise RuntimeError(f"More-size HTTP {res.status_code}: {body[:160]}")
    try:
        outer = json.loads(body)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"More-size response is not JSON: {body[:160]}") from exc

    if outer.get("encrypt") is True:
        decrypted = decrypt_more_size_response(outer["data"], outer["iv"], token)
    else:
        decrypted = outer.get("data")
        if not isinstance(decrypted, dict):
            raise RuntimeError(f"More-size returned no usable data: {body[:160]}")

    variants = decrypted.get("variants") or []
    top_url = decrypted.get("url")
    if not isinstance(top_url, str) or not top_url.startswith("http"):
        top_url = None

    samples: list[tuple[str, int | None]] = []
    if top_url:
        samples.append((top_url, extract_br(top_url)))
    for item in variants:
        if not isinstance(item, dict):
            continue
        if item.get("redirected") is False:
            continue
        url = item.get("url")
        if isinstance(url, str) and url.startswith("http") and not any(u == url for u, _ in samples):
            samples.append((url, extract_br(url)))

    out: list[tuple[int, bool, dict[str, Any]]] = []
    has_original = False
    for url, br in samples:
        is_original = br is None or br >= ORIGINAL_MIN_BR_KBPS
        if is_original:
            if has_original:
                continue
            has_original = True
        height = 2160 if url == top_url else infer_height_from_br(br, is_original)
        out.append((height, is_original, {
            "type": quality_label(height, is_original),
            "url": url,
            "size": None,
            "formatted_size": None,
        }))

    out.sort(key=lambda x: (-int(x[1]), -x[0]))
    return out


def fetch_more_size_variants(client: httpx.Client, raw: str, page_path: str,
                             token: str) -> tuple[list[tuple[int, bool, dict[str, Any]]], str | None]:
    """带一次 token 刷新的 4K 换取。返回 (变体列表, 错误说明)。"""
    last_error = None
    for attempt in range(2):
        try:
            variants = request_more_size(client, raw, token, page_path)
            return variants, None
        except Exception as exc:  # noqa: BLE001 - 上游形态多变，统一降级
            last_error = str(exc)
            if attempt == 0:
                try:
                    refreshed = run_parse_chain(client, raw, page_path)
                    new_token = refreshed.get("moreSizeToken")
                    if not isinstance(new_token, str):
                        raise RuntimeError("refreshed parse returned no moreSizeToken")
                    token = new_token
                except Exception as refresh_exc:  # noqa: BLE001
                    last_error = f"{last_error}; token refresh failed: {refresh_exc}"
                    break
    return [], last_error


def parse_video_url(raw: str) -> tuple[dict[str, Any], str | None]:
    """返回 (VideoParseResult 字典, warning 字符串或 None)。"""
    raw = raw.strip()
    platform, page_path = get_platform_and_path(raw)

    # httpx 默认 HTTP/1.1；显式 http2=False 锁定，规避上游 h2 断连
    with httpx.Client(timeout=20.0, http2=False, follow_redirects=True) as client:
        data = run_parse_chain(client, raw, page_path)

        videos: list[dict[str, Any]] = []
        for item in data.get("videos") or []:
            if isinstance(item, str):
                videos.append({"url": item, "video_fullinfo": None})
            elif isinstance(item, dict):
                fullinfo = []
                for info in item.get("video_fullinfo") or []:
                    if not isinstance(info, dict):
                        continue
                    qtype = info.get("type")
                    url = info.get("url")
                    if not qtype or not url:
                        continue
                    size = info.get("size")
                    formatted = None
                    if isinstance(size, int):
                        formatted = (f"{size / 1024 / 1024:.1f} MB" if size > 1024 * 1024
                                     else f"{size / 1024:.1f} KB")
                    fullinfo.append({"type": qtype, "url": url,
                                     "size": size, "formatted_size": formatted})
                videos.append({"url": item.get("url", ""), "video_fullinfo": fullinfo or None})

        warning = None
        if videos:
            token = data.get("moreSizeToken")
            if isinstance(token, str) and token:
                extra, error = fetch_more_size_variants(client, raw, page_path, token)
                first = videos[0]
                if first.get("video_fullinfo") is None:
                    first["video_fullinfo"] = []
                fullinfo = first["video_fullinfo"]
                for height, is_original, q in extra:
                    duplicate = any(is_original_label(e["type"]) == is_original and
                                    quality_label_height(e["type"]) == height for e in fullinfo)
                    if not duplicate:
                        fullinfo.append(q)
                sort_quality(fullinfo)
                first["video_fullinfo"] = fullinfo
                if error:
                    warning = f"4K 原画获取失败，已降级为转码画质（{error}）。"
                elif not extra:
                    warning = "该作品当前无法获取 4K 原画直链，已展示可用的最高转码画质。"
            else:
                warning = "上游未提供 4K 原画凭证，已展示转码画质。"

        pics = data.get("pics")
        if not isinstance(pics, list):
            pics = None
        else:
            pics = [p for p in pics if isinstance(p, str)]

        music = data.get("music") or {}
        audio_url = music.get("url") if isinstance(music, dict) else None
        audio_url = audio_url or data.get("music_url")

        result = {
            "title": data.get("title") or "无标题视频",
            "author": data.get("author") or data.get("nickname"),
            "cover": data.get("cover") or (pics[0] if pics else ""),
            "avatar": data.get("avatar"),
            "platform": platform,
            "videos": videos,
            "pics": pics,
            "audio_url": audio_url,
            "source_url": raw,
            "warning": warning,
        }
        return result, warning
