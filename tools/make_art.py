"""Make the icons and the globe's map again. Only needed after changing one of them.

    python tools/make_art.py icons
    python tools/make_art.py flags <folder with jp.png, us.png, …>
    python tools/make_art.py world <ne_110m_land.geojson> <ne_50m_admin_0_countries.geojson>

The icon is assets/face.png with a sign for a connection in its corner. The map is from
Natural Earth (naturalearthdata.com), which is in the public domain. So are the flags, which are
flagcdn.com/w80.zip.
"""

import json
import struct
import sys
from pathlib import Path

from PyQt6.QtCore import QBuffer, QIODevice, QPointF, Qt
from PyQt6.QtGui import QColor, QGuiApplication, QImage, QPainter, QPainterPath, QPolygonF

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "immersionvpn" / "assets"
YELLOW, BLACK = QColor("#fff000"), QColor("#0a0700")
WAVES = (
    "..#######..",
    ".#.......#.",
    "#..#####..#",
    "..#.....#..",
    "....###....",
    "...#...#...",
    ".....#.....",
    ".....#.....",
)
ACROSS, DOWN = 144, 72  # Cells of the map: 2.5 degrees each.


def icon(size: int) -> QImage:
    """Drawn on the picture's own grid of 48, so that the sign has the same coarse pixels."""
    art = QImage(str(ASSETS / "face.png")).convertToFormat(QImage.Format.Format_ARGB32)
    small = size < 40  # Waves could not be told apart there.
    middle, wide = (36.5, 10.5) if small else (37.5, 9.5)
    for y in range(48):
        for x in range(48):
            away = ((x + 0.5 - middle) ** 2 + (y + 0.5 - middle) ** 2) ** 0.5
            if away < wide:
                art.setPixelColor(x, y, YELLOW if away < wide - (2.5 if small else 1.2) else BLACK)
    if small:
        for y in range(48):
            for x in range(48):
                if ((x + 0.5 - middle) ** 2 + (y + 0.5 - middle) ** 2) ** 0.5 < 3.6:
                    art.setPixelColor(x, y, BLACK)
    else:
        for y, line in enumerate(WAVES):
            for x, cell in enumerate(line):
                if cell == "#":
                    art.setPixelColor(32 + x, 33 + y, BLACK)
    if size % 48:  # Large first, or the coarse pixels would differ in size.
        art = art.scaled(48 * 16, 48 * 16)
        return art.scaled(size, size, transformMode=Qt.TransformationMode.SmoothTransformation)
    return art.scaled(size, size)


def png(image: QImage) -> bytes:
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, "PNG")
    return bytes(buffer.data())


def flags(folder: str) -> None:
    """One picture of all, three times as large as shown. Each is 24 by 16, with 4 free on its right."""
    found = [path for path in sorted(Path(folder).glob("*.png")) if len(path.stem) == 2]
    across, wide, high = 16, 84, 48
    sheet = QImage(across * wide, -(-len(found) // across) * high, QImage.Format.Format_ARGB32)
    sheet.fill(Qt.GlobalColor.transparent)
    painter = QPainter(sheet)
    painter.setPen(QColor(0, 0, 0, 60))  # White flags need an edge.
    for number, path in enumerate(found):
        art = QImage(str(path)).scaled(
            72, high, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation
        )
        x = number % across * wide + (72 - art.width()) // 2
        y = number // across * high + (high - art.height()) // 2
        painter.drawImage(x, y, art)
        for edge in (0, 1):
            painter.drawRect(x + edge, y + edge, art.width() - 1 - 2 * edge, art.height() - 1 - 2 * edge)
    painter.end()
    sheet = sheet.convertToFormat(QImage.Format.Format_ARGB32)
    (ASSETS / "flags.png").write_bytes(png(sheet))
    (ASSETS / "flags.txt").write_text(" ".join(path.stem.upper() for path in found) + "\n", "ascii")


def icons() -> None:
    (ASSETS / "immersionvpn.png").write_bytes(png(icon(480)))
    sizes = 16, 20, 24, 32, 40, 48, 64, 96, 256
    pictures = [png(icon(size)) for size in sizes]
    head, at = struct.pack("<HHH", 0, 1, len(sizes)), 6 + 16 * len(sizes)
    for size, data in zip(sizes, pictures):
        head += struct.pack("<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32, len(data), at)
        at += len(data)
    (ROOT / "packaging" / "immersionvpn.ico").write_bytes(head + b"".join(pictures))


def world(land: str, countries: str) -> None:
    picture = QImage(ACROSS * 8, DOWN * 8, QImage.Format.Format_Grayscale8)
    picture.fill(0)
    painter = QPainter(picture)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor("white"))
    for feature in json.loads(Path(land).read_text("utf-8"))["features"]:
        shape = feature["geometry"]
        for polygon in [shape["coordinates"]] if shape["type"] == "Polygon" else shape["coordinates"]:
            path = QPainterPath()
            for ring in polygon:
                path.addPolygon(
                    QPolygonF(
                        [QPointF((x + 180) / 360 * ACROSS * 8, (90 - y) / 180 * DOWN * 8) for x, y in ring]
                    )
                )
            painter.drawPath(path)
    painter.end()
    rows = [
        "".join(
            "#"
            if sum(QColor(picture.pixel(x * 8 + i, y * 8 + j)).red() for i in range(8) for j in range(8))
            > 255 * 28
            else "."
            for x in range(ACROSS)
        )
        for y in range(DOWN)
    ]
    places = {}
    for feature in json.loads(Path(countries).read_text("utf-8"))["features"]:
        about = feature["properties"]
        code = about["ISO_A2_EH"] if len(about["ISO_A2_EH"]) == 2 else about["ISO_A2"]
        if len(code) == 2 and code.isalpha():
            places.setdefault(code, [round(about["LABEL_X"], 1), round(about["LABEL_Y"], 1)])
    (ASSETS / "world.json").write_text(
        json.dumps({"land": rows, "places": dict(sorted(places.items()))}, separators=(",", ":")), "utf-8"
    )
    print(*rows[::2], len(places), "places", sep="\n")


if __name__ == "__main__":
    app = QGuiApplication(sys.argv[:1])
    {"icons": icons, "flags": flags, "world": world}[sys.argv[1]](*sys.argv[2:])
