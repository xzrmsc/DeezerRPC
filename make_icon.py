import struct
import sys
from PySide6.QtCore import QBuffer, QIODevice, Qt
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPixmap


def render_png(size: int) -> bytes:
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)

    s = size / 64.0
    p.setBrush(QColor("#a238ff"))
    p.setPen(Qt.PenStyle.NoPen)
    p.drawRoundedRect(round(4 * s), round(4 * s), round(56 * s), round(56 * s), 14 * s, 14 * s)

    p.setBrush(QColor("#ffffff"))
    for x, y, w, h in ((16, 36, 8, 14), (28, 22, 8, 28), (40, 28, 8, 22)):
        p.drawRoundedRect(round(x * s), round(y * s), round(w * s), round(h * s), 3 * s, 3 * s)
    p.end()

    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    pm.save(buf, "PNG")
    return bytes(buf.data())


def build_ico(output_path: str = "app.ico") -> None:
    app = QGuiApplication(sys.argv)
    sizes = [16, 24, 32, 48, 64, 128, 256]
    images = [(sz, render_png(sz)) for sz in sizes]

    header = struct.pack("<HHH", 0, 1, len(images))
    offset = 6 + 16 * len(images)
    entries = []
    payloads = []

    for sz, data in images:
        dim = 0 if sz >= 256 else sz
        entries.append(struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(data), offset))
        payloads.append(data)
        offset += len(data)

    with open(output_path, "wb") as f:
        f.write(header + b"".join(entries) + b"".join(payloads))
    app.quit()


if __name__ == "__main__":
    build_ico()
    print("Generated app.ico")