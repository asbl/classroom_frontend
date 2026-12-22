"""Nur lesende Vorabprüfung einer zusammengeführten Classroom-Kopie."""

import json
from contextlib import closing
from datetime import date
from urllib.parse import unquote, urlsplit

from classroom_core import instances
from classroom_core.catalog.release import ReleaseStore
from classroom_core.config import Settings
from classroom_core.view_learning import learning_content
from classroom_core.view_rules import entries
from classroom_core.view_store import public_view

from .material_domain import domain_config


def _static_dependencies(db, bindings, today):
    count = 0
    for (raw,) in db.execute("SELECT positionen FROM classroom_auftraege WHERE expires>=?", (today,)):
        for position in json.loads(raw):
            path = unquote(urlsplit(position.get("url", "")).path).lstrip("/")
            if path.split("/", 1)[0] in bindings:
                count += 1
    return count


def inspect_copy(settings):
    host, bindings = domain_config(settings)
    if settings.product != "classroom" or not host:
        raise ValueError("Classroom mit konfigurierter Materialdomain erforderlich")
    instances.check_instance(settings)
    today = date.today().isoformat()
    store = ReleaseStore(settings.release_root)
    with closing(instances.readonly(settings.database)) as db:
        instances.verify(db)
        groups = db.execute("SELECT DISTINCT klasse, lerngruppe FROM codes WHERE revoked=0 AND expires>=?",
                            (today,)).fetchall()
        report = {
            "missing_classes": len({scope for scope, _ in groups} - bindings.keys()),
            "static_positions": _static_dependencies(db, bindings, today),
            "groups_without_material": 0,
            "classes": {},
        }
        for scope, uid in bindings.items():
            view = public_view(db, "material", uid)
            if not view or view.scope != scope or not view.rules.learning:
                raise RuntimeError(f"{scope}: Keine passende veröffentlichte Lernansicht")
            record = store.read_release(scope, view.selected_release)
            if not record:
                raise RuntimeError(f"{scope}: Release fehlt")
            report["classes"][scope] = {"release": record.release_id, "artifacts": len(record.artifacts)}
            for code_scope, group in groups:
                if scope != code_scope:
                    continue
                outline = learning_content(settings.release_root, view, group, db=db)
                if not any("action" in entry for lesson in outline for entry in entries(lesson)):
                    report["groups_without_material"] += 1
    return report


def main():
    report = inspect_copy(Settings.from_env())
    print(json.dumps(report, sort_keys=True))
    if any(report[k] for k in ("missing_classes", "static_positions", "groups_without_material")):
        raise SystemExit("Vor Umschaltung offene Zuordnungen oder statische Abhängigkeiten prüfen.")


if __name__ == "__main__":
    main()
