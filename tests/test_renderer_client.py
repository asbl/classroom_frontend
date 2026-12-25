from __future__ import annotations

import base64
from types import SimpleNamespace

import httpx
import pytest

from classroom_frontend.renderer_client import RendererError, render_document


def _settings():
    return SimpleNamespace(renderer_url="http://127.0.0.1:18108", renderer_token="0123456789abcdef",
                           renderer_timeout=12)


def test_client_sendet_paket_und_token_und_dekodiert_ausgaben(monkeypatch):
    calls = []

    class Client:
        def __init__(self, **kwargs):
            calls.append(("timeout", kwargs))

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

        def post(self, url, *, json, headers):
            calls.append((url, json, headers))
            if json["output"] == "pdf":
                content = base64.b64encode(b"%PDF-1.7 test").decode()
            else:
                content = "<html><body>gerendert</body></html>"
            return httpx.Response(200, json={"content": content, "warnings": ["Hinweis"]})

    monkeypatch.setattr(httpx, "Client", Client)
    html = render_document(_settings(), b"zip", "# Text", "html")
    assert html.content == "<html><body>gerendert</body></html>"
    assert html.warnings == ("Hinweis",)
    pdf = render_document(_settings(), b"zip", "# Text", "pdf")
    assert pdf.content == b"%PDF-1.7 test"
    url, payload, headers = calls[1]
    assert url == "http://127.0.0.1:18108/v1/render"
    assert base64.b64decode(payload["bundle"]) == b"zip"
    assert payload["text"] == "# Text"
    assert headers["Authorization"] == "Bearer 0123456789abcdef"


def test_client_meldet_konfiguration_und_dienstfehler(monkeypatch):
    with pytest.raises(RendererError, match="nicht konfiguriert") as error:
        render_document(SimpleNamespace(renderer_url="", renderer_token=""), b"zip", "Text", "html")
    assert error.value.status == 503

    class Client:
        def __init__(self, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

        def post(self, *args, **kwargs):
            return httpx.Response(422, json={"error": "Bild fehlt"})

    monkeypatch.setattr(httpx, "Client", Client)
    with pytest.raises(RendererError, match="Bild fehlt") as error:
        render_document(_settings(), b"zip", "Text", "html")
    assert error.value.status == 422


def test_client_weist_ungueltige_pdf_antwort_ab(monkeypatch):
    class Client:
        def __init__(self, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

        def post(self, *args, **kwargs):
            return httpx.Response(200, json={"content": "kein PDF", "warnings": []})

    monkeypatch.setattr(httpx, "Client", Client)
    with pytest.raises(RendererError, match="nicht korrekt kodiert"):
        render_document(_settings(), b"zip", "Text", "pdf")
