"""ClamAV INSTREAM. Nur eine vollständige Freigabe erlaubt die Speicherung."""
import asyncio
import logging
import os

LOG = logging.getLogger(__name__)
TIMEOUT = 20
BLOCK = 65536


class Fund(Exception):
    pass


class NichtVerfuegbar(Exception):
    pass


async def _scan(daten: bytes):
    host = os.getenv("OM_CLAMD_HOST")
    if host:
        reader, writer = await asyncio.open_connection(host, 3310, limit=4096)
    else:
        socket = os.getenv("OM_CLAMD_SOCKET", "/run/clamav/clamd.ctl")
        reader, writer = await asyncio.open_unix_connection(socket, limit=4096)
    try:
        writer.write(b"zINSTREAM\0")
        for i in range(0, len(daten), BLOCK):
            chunk = daten[i:i + BLOCK]
            writer.write(len(chunk).to_bytes(4, "big"))
            writer.write(chunk)
            await writer.drain()
        writer.write(bytes(4))
        await writer.drain()
        antwort = await reader.readuntil(b"\0")
        if antwort == b"stream: OK\0":
            return
        if antwort.startswith(b"stream: ") and antwort.endswith(b" FOUND\0"):
            raise Fund
        raise NichtVerfuegbar
    finally:
        writer.close()


async def pruefen(daten: bytes, plaetze: asyncio.Semaphore):
    try:
        async with asyncio.timeout(TIMEOUT), plaetze:
            await _scan(daten)
    except Fund:
        LOG.warning("ClamAV hat eine Datei abgewiesen.")
        raise
    except (OSError, EOFError, ValueError, asyncio.LimitOverrunError, NichtVerfuegbar) as exc:
        # Scannerantworten können vertrauliche Informationen enthalten.
        LOG.error("Keine Virenfreigabe (%s).", type(exc).__name__)
        raise NichtVerfuegbar from exc
