"""QR-Code, der mit seinem Rahmen mitwächst."""


def qr_svg(text: str) -> str:
    """Inline-SVG mit viewBox statt fester Größe; die Breite bestimmt das Stylesheet."""
    import segno
    return segno.make(text, error="m").svg_inline(omitsize=True, dark="#17191d", light="#ffffff")
