"""Pollinations API helpers for the Pollinations Blender extension.

This module has no bpy import, so it can be tested with plain Python.
Compatible with Blender 4.2+ (Python 3.11).
"""

from __future__ import annotations

import json
import ssl
import urllib.error
import urllib.parse
import urllib.request

GEN_BASE = "https://gen.pollinations.ai"
ENTER_BASE = "https://enter.pollinations.ai"
DEFAULT_MODEL = "black-forest-labs/flux.1-schnell"
FALLBACK_IMAGE_MODELS = [
    "black-forest-labs/flux.1-schnell",
    "tongyi-mai/z-image-turbo",
]
USER_AGENT = "pollinations-blender/1.0"
MODELS_TIMEOUT = 30
IMAGE_TIMEOUT = 180
AUTH_TIMEOUT = 20


class ApiError(Exception):
    """An error with a message that can be shown to the user."""


def _ssl_context():
    return ssl.create_default_context()


def _headers(api_key=None, json_body=False, accept="application/json"):
    headers = {"User-Agent": USER_AGENT, "Accept": accept}
    if json_body:
        headers["Content-Type"] = "application/json"
    if api_key:
        headers["Authorization"] = "Bearer " + api_key.strip()
    return headers


def _error_detail(body):
    if not body:
        return ""
    text = body.decode("utf-8", "replace").strip()
    try:
        data = json.loads(text)
    except (ValueError, TypeError):
        return text[:200]
    if isinstance(data, dict):
        err = data.get("error")
        if isinstance(err, dict):
            err = err.get("message") or err.get("code") or err
        for value in (err, data.get("message"), data.get("detail")):
            if value:
                return str(value)[:200]
    return text[:200]


def _http_error(status, body):
    if status == 401:
        hint = "Invalid or missing API key"
    elif status == 402:
        hint = "Not enough balance"
    elif status == 429:
        hint = "Rate limit reached"
    else:
        hint = "Request failed"
    msg = "{} (HTTP {})".format(hint, status)
    if status == 402:
        msg += ". Top up at enter.pollinations.ai/keys"
    detail = _error_detail(body)
    if detail:
        msg += ": " + detail
    return ApiError(msg)


def _request(url, headers, timeout):
    req = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=_ssl_context()) as resp:
            return resp.status, resp.headers.get("Content-Type", ""), resp.read()
    except urllib.error.HTTPError as exc:
        body = b""
        try:
            body = exc.read()
        except Exception:
            pass
        raise _http_error(exc.code, body) from None
    except urllib.error.URLError as exc:
        raise ApiError("Network error: " + str(exc.reason)) from None
    except (TimeoutError, OSError) as exc:
        raise ApiError("Network error: " + str(exc)) from None


def _post_json(url, payload, timeout=AUTH_TIMEOUT):
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url, data=body, headers=_headers(json_body=True), method="POST"
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=_ssl_context()) as resp:
            raw = resp.read()
            if not raw:
                return resp.status, {}
            try:
                return resp.status, json.loads(raw.decode("utf-8"))
            except (ValueError, TypeError):
                raise ApiError("Invalid response from server") from None
    except urllib.error.HTTPError as exc:
        raw = b""
        try:
            raw = exc.read()
        except Exception:
            pass
        try:
            data = json.loads(raw.decode("utf-8")) if raw else {}
        except (ValueError, TypeError):
            data = {}
        if isinstance(data, dict) and data.get("error"):
            return exc.code, data
        raise _http_error(exc.code, raw) from None
    except urllib.error.URLError as exc:
        raise ApiError("Network error: " + str(exc.reason)) from None
    except (TimeoutError, OSError) as exc:
        raise ApiError("Network error: " + str(exc)) from None


def parse_image_models(payload):
    """Return image models from a /models response, sorted for the UI.

    The default model comes first, then free models, then community models
    and paid-only models last.
    """
    if isinstance(payload, dict):
        payload = payload.get("data") or payload.get("models") or []
    if not isinstance(payload, list):
        return []
    result = []
    seen = set()
    for item in payload:
        if not isinstance(item, dict):
            continue
        if item.get("category") != "image":
            continue
        name = item.get("name")
        if not name or name in seen:
            continue
        seen.add(name)
        title = item.get("title") or name
        health = item.get("health") if isinstance(item.get("health"), dict) else {}
        result.append(
            {
                "id": name,
                "title": title,
                "paid_only": bool(item.get("paid_only")),
                "community": bool(item.get("community")),
                "health": health.get("status") or "unknown",
            }
        )
    result.sort(
        key=lambda m: (
            0 if m["id"] == DEFAULT_MODEL else 1,
            m["paid_only"],
            m["community"],
            0 if m["health"] == "healthy" else 1,
            m["id"].lower(),
        )
    )
    return result


def fetch_image_models(api_key=None, timeout=MODELS_TIMEOUT):
    """Load the live model list from gen.pollinations.ai/models."""
    _status, _content_type, body = _request(
        GEN_BASE + "/models",
        _headers(api_key, accept="application/json"),
        timeout,
    )
    try:
        payload = json.loads(body.decode("utf-8"))
    except (ValueError, TypeError):
        raise ApiError("Invalid model list from server") from None
    models = parse_image_models(payload)
    if not models:
        raise ApiError("The server returned no image models")
    return models


def build_image_url(prompt, model, width=1024, height=1024, seed=None):
    """Build the GET URL for gen.pollinations.ai/image/{prompt}."""
    params = [
        ("model", str(model)),
        ("width", str(int(width))),
        ("height", str(int(height))),
    ]
    if seed is not None and int(seed) >= 0:
        params.append(("seed", str(int(seed))))
    query = urllib.parse.urlencode(params)
    return "{}/image/{}?{}".format(
        GEN_BASE, urllib.parse.quote(prompt, safe=""), query
    )


def image_extension(data, content_type=""):
    """Pick a file extension from the image bytes or content type."""
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if data[:3] == b"\xff\xd8\xff":
        return "jpg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    ctype = (content_type or "").lower()
    if "png" in ctype:
        return "png"
    if "jpeg" in ctype or "jpg" in ctype:
        return "jpg"
    if "webp" in ctype:
        return "webp"
    return "png"


def fetch_image(
    prompt,
    model,
    width=1024,
    height=1024,
    seed=None,
    api_key="",
    timeout=IMAGE_TIMEOUT,
):
    """Generate an image and return (bytes, content_type)."""
    prompt = (prompt or "").strip()
    if not prompt:
        raise ApiError("Enter a prompt first")
    url = build_image_url(prompt, model, width, height, seed)
    _status, content_type, data = _request(
        url, _headers(api_key, accept="image/*"), timeout
    )
    ctype = (content_type or "").split(";")[0].strip().lower()
    if ctype == "image/svg+xml":
        raise ApiError(
            "This model returned SVG, which Blender cannot use as a texture. "
            "Pick another model."
        )
    if not ctype.startswith("image/") or not data:
        raise ApiError("The server did not return an image: " + _error_detail(data))
    return data, ctype


def device_start(client_id="", timeout=AUTH_TIMEOUT):
    """Start the Pollinations Pay device flow and return the device code data."""
    payload = {}
    client_id = (client_id or "").strip()
    if client_id:
        payload["client_id"] = client_id
    _status, data = _post_json(ENTER_BASE + "/api/device/code", payload, timeout)
    if not isinstance(data, dict) or not data.get("device_code"):
        raise ApiError(
            "Could not start sign-in: " + _error_detail(json.dumps(data).encode())
        )
    return data


def device_poll(device_code, timeout=AUTH_TIMEOUT):
    """Poll the device token endpoint once.

    Returns the parsed JSON. While pending it contains
    {"error": "authorization_pending"}. On success it contains "access_token".
    """
    _status, data = _post_json(
        ENTER_BASE + "/api/device/token", {"device_code": device_code}, timeout
    )
    return data if isinstance(data, dict) else {"error": "invalid_response"}


def fetch_username(api_key, timeout=AUTH_TIMEOUT):
    """Return the signed-in user name for a key, or None."""
    _status, _ctype, body = _request(
        ENTER_BASE + "/api/device/userinfo",
        _headers(api_key, accept="application/json"),
        timeout,
    )
    try:
        data = json.loads(body.decode("utf-8"))
    except (ValueError, TypeError):
        return None
    if not isinstance(data, dict):
        return None
    for field in ("preferred_username", "username", "name", "email", "sub"):
        value = data.get(field)
        if value:
            return str(value)
    return None
