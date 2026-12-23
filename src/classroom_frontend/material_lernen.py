"""Codegeschütztes Lernen in einer veröffentlichten Materialansicht."""

import re
import time

from fastapi import Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, Response

from classroom_core.catalog.release import ReleaseError
from classroom_core.codes import verify_code
from classroom_core.rueckmeldungen import verbesserungen
from classroom_core.stats import ERR_RE, MAX_MS
from classroom_core.userstorage import DiagnoseError, view_done
from classroom_core.view_learning import (
    LearningInputError,
    complete_learning_action,
    complete_round,
    complete_session,
    complete_test,
    learning_content,
)
from classroom_core.view_rules import entries
from classroom_core.view_store import public_view

from .material_zeitstrahl import timeline_html
from .release_seiten import lernadresse

_HEADERS = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}
# Eigene Erweiterung für die vorhandenen Mathe- und Informatik-Engines.
_BRIDGE = b"""<script>
for (const engine of [window.LA, window.IA]) {
  engine?.ext?.register({name: 'classroom-view', round({stars, correct, total, withHelp, durationMs}, context) {
    // Nur Kennungen der Fehlertypen und ihre Anzahl, niemals Antworten.
    const errors = {};
    for (const entry of context?.round?.entries ?? context?.shell?.round?.entries ?? []) {
      for (const code of Array.isArray(entry.err) ? entry.err.slice(0, 10) : []) {
        if (typeof code === 'string' && /^[A-Z][A-Z0-9_]{0,39}$/.test(code) &&
            (code in errors || Object.keys(errors).length < 40)) errors[code] = (errors[code] || 0) + 1;
      }
    }
    parent.postMessage({type: 'classroom-round', stars, correct, total, withHelp, durationMs, errors}, location.origin);
  }});
}
</script>"""
_SANDBOX = ("sandbox allow-scripts; default-src 'none'; script-src 'unsafe-inline'; "
            "style-src 'unsafe-inline'; img-src data: blob:; media-src data: blob:; font-src data:; "
            "base-uri 'none'; form-action 'none'; frame-ancestors 'self'")


def _error(status):
    return Response("Zugang oder Material nicht verfügbar.", status_code=status,
                    media_type="text/plain", headers=_HEADERS)


def _overview(outline, db, who, name):
    individual = who["kind"] == "einzeln"
    done = view_done(db, who["id"]) if individual else {}
    exercises, diagnoses, feedback = {}, {}, {}
    for lesson in outline:
        for entry in entries(lesson):
            action = entry.get("action")
            if action and action["type"] == "app":
                key = action["progress"]
                exercises[action["token"]] = {"key": key, "result": done.get(key)}
            if entry.get("diagnose"):
                meta = entry["diagnose"]
                diagnoses[meta["token"]] = {key: meta[key] for key in ("key", "aliases", "value", "erst", "geprueft")}
            if entry.get("feedback"):
                feedback[entry["feedback"]["token"]] = f'{lesson["event"]}|{entry["name"]}'
    return JSONResponse({"name": name, "html": timeline_html(outline), "individual": individual,
                         "exercises": exercises, "diagnoses": diagnoses, "feedback": feedback,
                         "verbessert": verbesserungen(db, who["klasse"])}, headers=_HEADERS)


def register_learning_view(app):
    base = "/classroom/ansicht/{public_id}/lernen"

    @app.get(base)
    @app.post(base + "/{operation}/{token}")
    async def learn(request: Request, public_id: str, operation: str = "", token: str = ""):
        return await learn_material(app, request, public_id, operation, token)


async def learn_material(app, request, public_id, operation="", token="", *, bindings=None):
    if app.state.settings.product != "classroom":
        return _error(404)
    if request.method == "GET":
        operation, token = "", None
    elif operation not in ("app", "pdf", "seite", "stand", "bild", "diagnose", "feedback", "test"):
        return _error(404)
    settings, db = app.state.settings, app.state.db
    code = request.headers.get("X-Code", "")
    payload, result, event_id = None, None, None
    if operation == "app":
        code = (await request.form()).get("code")
    elif operation in ("stand", "diagnose", "feedback", "test"):
        try:
            payload = await request.json()
        except ValueError:
            return _error(400)
        if not isinstance(payload, dict):
            return _error(400)
        if operation == "stand":
            result = {k: payload.get(k) for k in ("stars", "correct", "total")}
            with_help = payload.get("withHelp", 0)
            duration = payload.get("durationMs")
            event_id = payload.get("eventId")
            if (not all(type(v) is int for v in result.values()) or not 0 <= result["stars"] <= 3
                    or not 0 <= result["correct"] <= result["total"] <= 10000 or not result["total"]
                    or type(with_help) is not int or not 0 <= with_help
                    or result["correct"] + with_help > result["total"]):
                return _error(400)
            if duration is not None:
                if type(duration) is not int or not 0 <= duration <= MAX_MS:
                    return _error(400)
                result["durationMs"] = duration
            if "withHelp" in payload:
                result["withHelp"] = with_help
            if event_id is not None and (not isinstance(event_id, str)
                                         or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", event_id)):
                return _error(400)
            errors = payload.get("errors", {})
            if (not isinstance(errors, dict) or len(errors) > 40
                    or any(not ERR_RE.fullmatch(typ) or type(n) is not int or n < 1 for typ, n in errors.items())
                    or sum(errors.values()) > 10 * result["total"]):
                return _error(400)
            if errors:
                result["errors"] = errors
            result["ts"] = int(time.time())
    who = verify_code(db, code, settings.code_pepper) if isinstance(code, str) else None
    if bindings is not None:
        public_id = bindings.get(who["klasse"]) if who else None
        if not public_id:
            return _error(403)
    view = public_view(db, "material", public_id)
    if not view or not view.rules.learning:
        return _error(404)
    if not who or who["klasse"] != view.scope:
        return _error(403)
    try:
        content = await run_in_threadpool(learning_content, settings.release_root, view,
                                          who["lerngruppe"], token, operation,
                                          db=db, who=who, payload=payload)
    except LearningInputError:
        return _error(400)
    except (ReleaseError, OSError):
        return _error(404)
    if (public_view(db, "material", public_id) != view
            or verify_code(db, code, settings.code_pepper) != who):
        return _error(403)
    if operation in ("diagnose", "feedback"):
        try:
            result = complete_learning_action(db, who, operation, content)
        except DiagnoseError as error:
            return _error(error.status)
        return JSONResponse(result, headers=_HEADERS)
    if operation == "seite":
        prefix = "/inhalt/" if bindings is not None else "/classroom/inhalt/"
        adresse = lernadresse(settings, prefix, view, who["id"], content)
        return JSONResponse({"url": adresse}, headers=_HEADERS) if adresse else _error(404)
    if operation == "test":
        return JSONResponse(complete_test(db, who, content), headers=_HEADERS)
    if operation == "bild":
        return Response(content, media_type="image/jpeg", headers=_HEADERS)
    if operation == "pdf":
        return Response(content, media_type="application/pdf", headers={
            **_HEADERS, "Content-Disposition": 'attachment; filename="Material.pdf"',
            "Content-Security-Policy": "sandbox; default-src 'none'"})
    if operation == "app":
        return Response(content + _BRIDGE, media_type="text/html", headers={
            **_HEADERS, "Content-Security-Policy": _SANDBOX, "Referrer-Policy": "no-referrer"})
    if operation == "stand":
        try:
            result = complete_round(db, who, content, result, event_id)
        except ValueError:
            return _error(409)
        return JSONResponse(result, headers=_HEADERS)
    complete_session(db, who)
    return _overview(content, db, who, view.name)
