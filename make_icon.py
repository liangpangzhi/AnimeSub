"""Render app_icon.svg to a standard multi-size 32-bit ICO and PNG preview."""
import os
import struct
import sys

os.environ["QT_QPA_PLATFORM"] = "offscreen"
from PySide6.QtCore import QRectF
from PySide6.QtGui import QFontDatabase, QGuiApplication, QImage, QPainter
from PySide6.QtSvg import QSvgRenderer

WORK = os.path.dirname(os.path.abspath(__file__))
SVG = os.path.join(WORK, "app", "app_icon.svg")
ICO = os.path.join(WORK, "app", "app.ico")
PNG = os.path.join(WORK, "app", "app_icon.png")
SIZES = [16, 24, 32, 48, 64, 128, 256]


def render(renderer, size):
    img = QImage(size, size, QImage.Format_ARGB32)
    img.fill(0)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing, True)
    p.setRenderHint(QPainter.SmoothPixmapTransform, True)
    renderer.render(p, QRectF(0, 0, size, size))
    p.end()
    return img


def dib_blob(img):
    w = h = img.width()
    xor = bytearray()
    # BMP DIB stores rows bottom-up, bytes BGRA
    for y in range(h - 1, -1, -1):
        ptr = img.scanLine(y)
        # ARGB32 little-endian = B,G,R,A
        xor.extend(bytes(ptr))
    mask_row = ((w + 31) // 32) * 4
    and_mask = bytes(mask_row * h)
    header = struct.pack("<IiiHHIIiiII", 40, w, h * 2, 1, 32, 0, len(xor) + len(and_mask), 0, 0, 0, 0)
    return header + bytes(xor) + and_mask


def main():
    app = QGuiApplication(sys.argv)
    # Offscreen QPA does not enumerate system fonts; load CJK font explicitly for SVG <text>.
    for fp in (r"C:\Windows\Fonts\msyhbd.ttc", r"C:\Windows\Fonts\msyh.ttc", r"C:\Windows\Fonts\simhei.ttf"):
        if os.path.isfile(fp):
            QFontDatabase.addApplicationFont(fp)
            break
    r = QSvgRenderer(SVG)
    if not r.isValid():
        raise RuntimeError("SVG 无效：" + SVG)
    blobs = [(s, dib_blob(render(r, s))) for s in SIZES]
    out = bytearray(struct.pack("<HHH", 0, 1, len(blobs)))
    offset = 6 + 16 * len(blobs)
    for s, blob in blobs:
        out.extend(struct.pack("<BBBBHHII", s if s < 256 else 0, s if s < 256 else 0,
                               0, 0, 1, 32, len(blob), offset))
        offset += len(blob)
    for _, blob in blobs:
        out.extend(blob)
    with open(ICO, "wb") as f:
        f.write(out)
    render(r, 512).save(PNG, "PNG")
    print("ICO:", ICO, len(out), "bytes; PNG:", PNG)


if __name__ == "__main__":
    main()
