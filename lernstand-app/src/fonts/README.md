# Mitgelieferte PDF-Schriften

- `DejaVuSans.ttf`: Standardschrift; Lizenz in `LICENSE`.
- `NotoSansSC-Regular.ttf`: Ersatzschrift für zusätzliche Namenszeichen. Wird vom eigenen Server nur bei Bedarf geladen und je PDF auf die tatsächlich verwendeten Glyphen reduziert. Lizenz: `NotoSansCJK-LICENSE` (SIL OFL).

Quelle der Ersatzschrift: https://github.com/notofonts/noto-cjk/tree/main/Sans/Variable/TTF/Subset
Datei: `NotoSansSC-VF.ttf`, abgerufen am 16.09.2026.

Die variable TTF wurde mit FontTools 4.65.0 auf Gewicht 400 festgelegt. Die Glyphendaten sind auf vier Byte ausgerichtet, damit das PDF-Fontkit beim Erstellen kurzer `loca`-Tabellen keine Glyphen beschädigt. Diese Anpassung ist für den PDF-Export erforderlich.

Reproduktion mit FontTools:

```python
from fontTools.ttLib import TTFont
from fontTools.varLib.instancer import instantiateVariableFont
font = instantiateVariableFont(TTFont("NotoSansSC-VF.ttf"), {"wght": 400}, inplace=True)
font["glyf"].padding = 4
font.save("NotoSansSC-Regular.ttf")
```

SHA-256 Quelldatei: `d68bafcb48a2707749396aa12bbbd833cb70401f3a9a689fd2902c7e0d295964`

SHA-256 mitgelieferte Datei: `48a574510d6c4fedf146e1dfda8cf264dd3dd675ad0fb5afaefd7d245809b2eb`
