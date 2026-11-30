"""Minimalny koder PNG (tylko biblioteka standardowa) - do zrzutów ekranu z Windows i trybu testowego."""
import struct
import zlib


def encode_png(width, height, rgb_rows):
    """rgb_rows: lista wierszy od góry, każdy to bytes długości width*3 (R, G, B)."""
    raw = bytearray()
    for row in rgb_rows:
        raw += b"\x00" + row  # filtr 0 (brak) dla każdego wiersza
    def chunk(tag, data):
        return (struct.pack(">I", len(data)) + tag + data +
                struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))
    return (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(bytes(raw), 6))
            + chunk(b"IEND", b""))
