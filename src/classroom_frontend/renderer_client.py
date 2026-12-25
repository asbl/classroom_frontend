"""HTTP-Client für den separaten material-renderer-Dienst.

Bewusst keine Engine-Importe: Classroom validiert Release-Zugriffe und reicht
nur das gespeicherte Renderpaket plus Bearbeitungstext an den internen Dienst.
"""
from __future__ import annotations

import base64
import binascii
from dataclasses import dataclass

import httpx

MAX_BUNDLE = 32 * 1024 * 1024
MAX_TEXT = 512 * 1024
MAX_OUTPUT = 80 * 1024 * 1024
MAX_RESPONSE = 120 * 1024 * 1024


class RendererError(RuntimeError):
    def __init__(self, message: str, status: int = 502):
        super().__init__(message)
        self.status = status


@dataclass(frozen=True)
class Rendered:
    content: str | bytes
    warnings: tuple[str, ...] = ()


def render_document(settings, bundle: bytes, text: str, output: str) -> Rendered:
    if output not in {"html", "pdf"}:
        raise RendererError("Unbekannte Ausgabeform.", 500)
    if not isinstance(bundle, bytes) or not bundle or len(bundle) > MAX_BUNDLE:
        raise RendererError("Das Renderpaket fehlt oder ist zu groß.", 409)
    if not isinstance(text, str) or len(text.encode("utf-8")) > MAX_TEXT:
        raise RendererError("Der Bearbeitungstext ist zu groß.", 413)
    basis = getattr(settings, "renderer_url", "").rstrip("/")
    token = getattr(settings, "renderer_token", "")
    if not basis or not token:
        raise RendererError(
            "Online-Rendering ist noch nicht konfiguriert. Der Administrator muss OM_RENDERER_URL "
            "und OM_RENDERER_TOKEN setzen.", 503)
    timeout = getattr(settings, "renderer_timeout", 300)
    payload = {"bundle": base64.b64encode(bundle).decode("ascii"), "text": text, "output": output}
    try:
        with httpx.Client(timeout=httpx.Timeout(timeout, connect=10), follow_redirects=False) as client:
            response = client.post(basis + "/v1/render", json=payload,
                                   headers={"Authorization": f"Bearer {token}"})
    except (httpx.TimeoutException, httpx.NetworkError, httpx.HTTPError) as error:
        raise RendererError("Der Renderdienst ist nicht erreichbar.", 503) from error
    if len(response.content) > MAX_RESPONSE:
        raise RendererError("Die Antwort des Renderdienstes ist zu groß.", 502)
    if response.status_code != 200:
        try:
            detail = response.json().get("error") or response.json().get("detail")
        except (ValueError, AttributeError):
            detail = ""
        message = str(detail or "Der Renderdienst konnte das Blatt nicht erzeugen.")[:1200]
        status = 503 if response.status_code in {401, 403, 404, 408, 429, 500, 502, 503, 504} else 422
        raise RendererError(message, status)
    try:
        data = response.json()
        content = data["content"]
        warnings = data.get("warnings", [])
    except (ValueError, KeyError, TypeError, AttributeError) as error:
        raise RendererError("Der Renderdienst hat eine ungültige Antwort gesendet.", 502) from error
    if not isinstance(warnings, list) or not all(isinstance(item, str) for item in warnings):
        raise RendererError("Der Renderdienst hat ungültige Warnungen gesendet.", 502)
    if output == "html":
        if not isinstance(content, str) or len(content.encode("utf-8")) > MAX_OUTPUT:
            raise RendererError("Die HTML-Ausgabe ist ungültig oder zu groß.", 502)
        return Rendered(content, tuple(warnings[:30]))
    try:
        pdf = base64.b64decode(content, validate=True)
    except (binascii.Error, ValueError, TypeError) as error:
        raise RendererError("Die PDF-Ausgabe ist nicht korrekt kodiert.", 502) from error
    if not pdf.startswith(b"%PDF") or len(pdf) > MAX_OUTPUT:
        raise RendererError("Die PDF-Ausgabe ist ungültig oder zu groß.", 502)
    return Rendered(pdf, tuple(warnings[:30]))
