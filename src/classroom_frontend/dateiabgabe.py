"""Eine begrenzte Anlage pro Abgabe, ohne öffentliches Dateiverzeichnis."""
from html import escape
import re
from urllib.parse import quote

from fastapi import Request
from fastapi.responses import Response
from starlette.datastructures import UploadFile
from starlette.formparsers import FormParser, MultiPartException, MultiPartParser

LIMIT = 5 * 1024 * 1024
TEXT = {"txt", "md", "csv", "py", "java", "js", "html", "css", "json"}
FORMAT = {"png", "jpg", "jpeg", "pdf"} | TEXT
ACCEPT = ",".join("." + ext for ext in sorted(FORMAT))
HINWEIS = "Virengeprüfter Upload · eine Datei bis 5 MiB · " + ", ".join(sorted(FORMAT))


class ZuGross(MultiPartException):
    pass


async def _begrenzt(request, limit):
    rest = limit
    async for chunk in request.stream():
        rest -= len(chunk)
        if rest < 0:
            raise ZuGross("Datei zu groß.")
        yield chunk


def _pruefen(name, daten):
    if (not re.fullmatch(r"[\w-][\w ().-]{0,110}\.[a-zA-Z0-9]{1,5}", name) or ".." in name
            or not daten):
        raise ValueError
    ext = name.rsplit(".", 1)[1].lower()
    if ext not in FORMAT:
        raise ValueError
    if ext in TEXT:
        if "\0" in daten.decode("utf-8"):
            raise ValueError
    elif ext == "pdf":
        if not daten.startswith(b"%PDF-") or not daten.rstrip().endswith(b"%%EOF"):
            raise ValueError
    elif ext == "png":
        if not daten.startswith(b"\x89PNG\r\n\x1a\n") or not daten.endswith(b"IEND\xae\x42\x60\x82"):
            raise ValueError
    elif not daten.startswith(b"\xff\xd8\xff") or not daten.endswith(b"\xff\xd9"):
        raise ValueError


async def lesen(request: Request, erlaubt: bool):
    typ = request.headers.get("content-type", "").partition(";")[0].strip().lower()
    stream = _begrenzt(request, (LIMIT if erlaubt else 0) + 65536)
    if typ == "multipart/form-data":
        form = await MultiPartParser(request.headers, stream, max_files=1, max_fields=1).parse()
    elif typ == "application/x-www-form-urlencoded":
        form = await FormParser(request.headers, stream).parse()
    else:
        raise ValueError
    try:
        text, datei = form.get("text", ""), form.get("datei")
        if not isinstance(text, str) or set(form) - {"text", "datei"} or len(form.getlist("text")) > 1:
            raise ValueError
        text = text.strip()
        if datei is None or datei == "" or (isinstance(datei, UploadFile) and not datei.filename and not datei.size):
            return text, None
        if not erlaubt or not isinstance(datei, UploadFile) or not datei.filename:
            raise ValueError
        daten = await datei.read(LIMIT + 1)
        if len(daten) > LIMIT:
            raise ZuGross("Datei zu groß.")
        _pruefen(datei.filename, daten)
        return text, (datei.filename, daten)
    finally:
        await form.close()


def anzeige(a, url):
    html = f'<blockquote>{escape(a["antwort"])}</blockquote>' if a["antwort"] else ""
    if a["dateiname"]:
        name = escape(a["dateiname"])
        label = f'{name} · {(a["bytes"] + 1023) // 1024} KiB'
        html += f'<p><a download href="{url}">Datei herunterladen · {label}</a></p>' if url else f'<p>{label}</p>'
    return html


def download(db, aid, mid):
    row = db.execute("SELECT name,inhalt FROM classroom_dateien WHERE auftrag=? AND mitglied=?",
                     (aid, mid)).fetchone()
    if not row:
        return Response(status_code=404)
    name, daten = row
    if name.rsplit(".", 1)[-1].lower() in TEXT - {"txt", "md"}:
        name += ".txt"
    return Response(daten, media_type="application/octet-stream", headers={
        "Content-Disposition": "attachment; filename*=UTF-8''" + quote(name, safe=""),
        "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff",
        "Content-Security-Policy": "default-src 'none'; sandbox", "Cross-Origin-Resource-Policy": "same-origin",
    })
