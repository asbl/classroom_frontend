"""Ein Codefeld: Auftragscode oder persönlicher Code, und Codekarten mit QR-Code."""
import re

from classroom_frontend.qr import qr_svg


def test_qr_waechst_mit_dem_rahmen():
    svg = qr_svg("https://classroom.example.org/classroom.html#code=ABCDEF123456")
    kopf = svg.split(">", 1)[0]
    assert "viewBox" in kopf and not re.search(r'\s(width|height)=', kopf)
