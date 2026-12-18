"""Bureau HTTP boundary: request parsing, files, and response serialization."""

import asyncio
import gzip
import json
from pathlib import Path
from typing import Any

from anyio import from_thread
from pydantic import TypeAdapter, ValidationError
from starlette.datastructures import UploadFile
from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, Response, StreamingResponse
from starlette.staticfiles import StaticFiles
from werkzeug.datastructures import Accept
from werkzeug.http import parse_accept_header, parse_options_header

from bureau.core.service_result import (
    ServicePayload, localized_message, resolve_localized_value,
)
from bureau.web.error_codes import ERROR_CODES, error_code_for


_JSON_OBJECT = TypeAdapter(dict[str, Any])
_TEXT_PARAMETERS = TypeAdapter(dict[str, str])
_UNREAD = object()


def text_parameters(items):
    values = {}
    for key, value in items:
        if not isinstance(value, UploadFile):
            values.setdefault(key, value)
    return _TEXT_PARAMETERS.validate_python(values, strict=True)


class EventStream(StreamingResponse):
    async def __call__(self, scope, receive, send):
        stream = asyncio.create_task(self.stream_response(send))
        disconnect = asyncio.create_task(self.listen_for_disconnect(receive))
        try:
            done, _ = await asyncio.wait(
                (stream, disconnect), return_when=asyncio.FIRST_COMPLETED,
            )
            for task in done:
                await task
        finally:
            for task in (stream, disconnect):
                if not task.done():
                    task.cancel()
            await asyncio.gather(stream, disconnect, return_exceptions=True)
            await self.close_stream()

    async def close_stream(self):
        try:
            await self.body_iterator.aclose()
        finally:
            if self.background is not None:
                await self.background()


class RequestData:
    def __init__(self, request: Request, endpoint: str):
        self.raw = request
        self.path = request.url.path
        self.method = request.method
        self.headers = request.headers
        self.host = request.headers.get("host") or request.url.netloc
        self.remote_addr = request.client.host if request.client else ""
        self.is_secure = request.url.scheme == "https"
        self.view_args = request.path_params
        self.args = text_parameters(request.query_params.multi_items())
        self.endpoint = endpoint
        self.mimetype, _ = parse_options_header(self.headers.get("content-type"))
        self.is_json = (
            self.mimetype == "application/json" or self.mimetype.endswith("+json")
        )
        length = self.headers.get("content-length")
        self.content_length = int(length) if length and length.isdecimal() else None
        self._json = _UNREAD
        self._form = None
        self._fields = None

    def _read_json(self):
        body = from_thread.run(self.raw.body)
        try:
            return _JSON_OBJECT.validate_json(body)
        except ValidationError:
            return None

    def get_json(self, *, silent=False, force=False):
        if not (force or self.is_json):
            return None
        if self._json is _UNREAD:
            self._json = self._read_json()
        if self._json is None and not silent:
            raise HTTPException(400, localized_message("api.invalidJson"))
        return self._json

    async def read_body(self, limit):
        body = bytearray()
        async for chunk in self.raw.stream():
            remaining = limit - len(body)
            body.extend(chunk[:remaining])
            if len(body) >= limit:
                break
        return bytes(body)

    def read_transfer(self, limit):
        return from_thread.run(self.read_body, limit)

    @property
    def form(self):
        if self._fields is None:
            self._fields = text_parameters(self._form_data().multi_items())
        return self._fields

    def files(self, name):
        return [
            value for value in self._form_data().getlist(name)
            if isinstance(value, UploadFile) and value.filename
        ]

    def _form_data(self):
        if self._form is None:
            self._form = from_thread.run(self.read_form)
        return self._form

    async def read_form(self):
        return await self.raw.form(max_part_size=500_000)

    async def close(self):
        await self.raw.close()


def send_file(request, path, *, media_type=None, download_name=None, conditional=True):
    stat_result = Path(path).stat()
    result = FileResponse(
        path, media_type=media_type, filename=download_name, stat_result=stat_result,
    )
    result.headers["Cache-Control"] = "no-cache"
    if conditional and StaticFiles().is_not_modified(result.headers, request.headers):
        return Response(status_code=304, headers={
            name: result.headers[name] for name in ("ETag", "Cache-Control")
        })
    return result


def as_response(result, endpoint, request=None, *, translate_error=None):
    status = 200
    if isinstance(result, tuple):
        result, status = result
    if isinstance(result, ServicePayload):
        response = JSONResponse(result.data, status_code=status)
        if result.no_store:
            response.headers["Cache-Control"] = "private, no-store"
    elif isinstance(result, Response):
        response = result
        if status != 200:
            response.status_code = status
    else:
        response = JSONResponse(result, status_code=status)
    if isinstance(response, JSONResponse):
        data = json.loads(response.body)
        localized_data = localize_error_fields(data, translate_error)
        if (
            response.status_code >= 400
            and isinstance(localized_data, dict)
            and "error" in localized_data
        ):
            if localized_data.get("code") not in ERROR_CODES:
                localized_data["code"] = error_code_for(
                    endpoint, response.status_code,
                )
        if localized_data != data:
            response.body = response.render(localized_data)
            response.headers["Content-Length"] = str(len(response.body))
    return compress_response(response, request) if request is not None else response


def localize_error_fields(value, translate_error):
    return _localize_value(value, translate_error)


def _localize_value(value, translate_error, *, nested_parameters=False):
    if nested_parameters:
        return resolve_localized_value(value, translate_error)
    if isinstance(value, list):
        return [
            _localize_value(
                item, translate_error, nested_parameters=nested_parameters,
            )
            for item in value
        ]
    if not isinstance(value, dict):
        return value
    result = {}
    for key, item in value.items():
        if key in {"error", "sdk_error", "copilot_error", "message", "reply",
                   "notice", "warning", "label", "blocked"} \
                and isinstance(item, dict) and set(item) == {
            "$bureau_message", "parameters",
        }:
            result[key] = resolve_localized_value(item, translate_error)
        else:
            result[key] = _localize_value(
                item,
                translate_error,
                nested_parameters=nested_parameters,
            )
    return result


def compress_response(response, request):
    mimetype = response.headers.get("content-type", "").partition(";")[0]
    textual = mimetype.startswith("text/") or mimetype in {
        "application/javascript", "application/json",
    }
    if textual or (response.status_code == 304 and request.endpoint == "static"):
        response.headers.add_vary_header("Accept-Encoding")
    if (
        response.status_code != 200 or not textual
        or response.headers.get("Content-Encoding")
        or parse_accept_header(request.headers.get("Accept-Encoding"), Accept).quality("gzip") <= 0
    ):
        return response
    if isinstance(response, FileResponse):
        if request.endpoint != "static" or request.headers.get("Range"):
            return response
        if int(response.headers["Content-Length"]) <= 1024:
            return response
        body = Path(response.path).read_bytes()
    else:
        body = getattr(response, "body", b"")
    if len(body) <= 1024:
        return response
    compressed = gzip.compress(body, compresslevel=6, mtime=0)
    if len(compressed) >= len(body):
        return response
    if isinstance(response, FileResponse):
        return compressed_file(response, compressed)
    response.body = compressed
    set_compression_headers(response, compressed)
    return response


def compressed_file(response, compressed):
    packed = Response(compressed, headers=dict(response.headers))
    set_compression_headers(packed, compressed)
    return packed


def set_compression_headers(response, compressed):
    response.headers["Content-Encoding"] = "gzip"
    response.headers["Content-Length"] = str(len(compressed))
    if "ETag" in response.headers:
        del response.headers["ETag"]
