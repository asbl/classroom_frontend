"""Sichtbare H5P-Aktivitäten einer Kursversion für Cockpit und Lerngruppen."""

from classroom_core.view_releases import select_release_details


def aktivitaeten(settings, view):
    """Erlaubte Aufgaben der gewählten Version, identifiziert durch Kurs, ID und Paket."""
    selection = select_release_details(settings.release_root, view.scope, "course", view.selected_release)
    catalog = selection.catalog
    kurs = catalog.collections[0].collection_id
    prefix = f"h5p:{kurs}:"
    result = {}
    for _, section, p in catalog.placement_refs():
        item = catalog.items[p.material_id]
        if (section.hidden or item.visibility != "public" or item.kind == "loesung"
                or item.player != "h5p" or not p.material_id.startswith(prefix)):
            continue
        version = catalog.version_of(p)
        if version.sha256:
            key = p.material_id[len(prefix):], version.sha256.lower()
            result[key] = (section.title or "Kapitel", item.title or "Aktivität")
    return kurs, result
