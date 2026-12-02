"""Deterministic 8-bit indexed PNG read/write (stdlib only).

The enemy sprite atlas stores *palette indices*, never runtime RGB: the SMS
sprite palette is applied when the game builds a surface, so the same atlas
tile can be drawn with any CRAM palette (gameplay, title, hit flash, ...).
A palette PNG is the natural container for that, and it keeps the asset
human-inspectable without baking colours in.

Only the tiny subset this project needs is implemented:

* write: 8-bit palette (colour type 3), filter type 0 on every scanline,
  zlib level 9 - so the same pixels always produce the same bytes;
* read: 8-bit palette, non-interlaced, all five PNG filters.

No third-party imaging library is required, so the extractor and the runtime
decode the very same bytes the very same way.  The palette written by the
extractor is a fixed 16-step grey ramp (index i -> i*17); it exists only so
the sheet is viewable - nothing in the game reads the PNG palette, it reads
the indices.
"""
import struct
import zlib

SIGNATURE = b'\x89PNG\r\n\x1a\n'
# One grey level per SMS colour index, so the sheet is readable as an image.
GREY16 = tuple((i * 17, i * 17, i * 17) for i in range(16))


def _chunk(tag, data):
    return (struct.pack('>I', len(data)) + tag + data +
            struct.pack('>I', zlib.crc32(tag + data) & 0xFFFFFFFF))


def encode(width, height, rows, palette=GREY16):
    """(width, height, rows of palette indices) -> deterministic PNG bytes."""
    if len(rows) != height:
        raise ValueError('expected %d rows, got %d' % (height, len(rows)))
    if len(palette) > 256:
        raise ValueError('palette too long (%d entries)' % len(palette))
    for row in rows:
        if len(row) != width:
            raise ValueError('row width %d != %d' % (len(row), width))
        if any(v >= len(palette) for v in row):
            raise ValueError('palette index out of range')
    ihdr = struct.pack('>IIBBBBB', width, height, 8, 3, 0, 0, 0)
    plte = b''.join(bytes(entry) for entry in palette)
    raw = bytearray()
    for row in rows:
        raw.append(0)                       # filter type 0 (None)
        raw.extend(row)
    # Fixed level/strategy: identical pixels -> identical deflate stream.
    comp = zlib.compress(bytes(raw), 9)
    return (SIGNATURE + _chunk(b'IHDR', ihdr) + _chunk(b'PLTE', plte) +
            _chunk(b'IDAT', comp) + _chunk(b'IEND', b''))


def write(path, width, height, rows, palette=GREY16):
    data = encode(width, height, rows, palette)
    with open(path, 'wb') as f:
        f.write(data)
    return len(data)


def _unfilter(raw, width, height):
    rows = []
    prev = bytearray(width)
    pos = 0
    for _ in range(height):
        if pos >= len(raw):
            raise ValueError('truncated PNG image data')
        ftype = raw[pos]
        pos += 1
        line = bytearray(raw[pos:pos + width])
        if len(line) != width:
            raise ValueError('truncated PNG scanline')
        pos += width
        if ftype == 0:
            pass
        elif ftype == 1:                    # Sub
            for i in range(1, width):
                line[i] = (line[i] + line[i - 1]) & 0xFF
        elif ftype == 2:                    # Up
            for i in range(width):
                line[i] = (line[i] + prev[i]) & 0xFF
        elif ftype == 3:                    # Average
            for i in range(width):
                left = line[i - 1] if i else 0
                line[i] = (line[i] + ((left + prev[i]) >> 1)) & 0xFF
        elif ftype == 4:                    # Paeth
            for i in range(width):
                a = line[i - 1] if i else 0
                b = prev[i]
                c = prev[i - 1] if i else 0
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                pred = a if (pa <= pb and pa <= pc) else (b if pb <= pc else c)
                line[i] = (line[i] + pred) & 0xFF
        else:
            raise ValueError('unsupported PNG filter type %d' % ftype)
        rows.append(bytes(line))
        prev = line
    return rows


def decode(data):
    """PNG bytes -> (width, height, rows of palette indices, palette)."""
    if data[:8] != SIGNATURE:
        raise ValueError('not a PNG file')
    pos = 8
    idat = bytearray()
    palette = None
    width = height = depth = ctype = interlace = None
    seen_end = False
    while pos + 8 <= len(data):
        length = struct.unpack('>I', data[pos:pos + 4])[0]
        tag = data[pos + 4:pos + 8]
        body = data[pos + 8:pos + 8 + length]
        pos += 12 + length
        if tag == b'IHDR':
            (width, height, depth, ctype,
             _comp, _filt, interlace) = struct.unpack('>IIBBBBB', body)
        elif tag == b'PLTE':
            palette = [tuple(body[i:i + 3]) for i in range(0, len(body), 3)]
        elif tag == b'IDAT':
            idat.extend(body)
        elif tag == b'IEND':
            seen_end = True
            break
    if width is None:
        raise ValueError('PNG has no IHDR chunk')
    if not seen_end:
        raise ValueError('PNG has no IEND chunk')
    if depth != 8 or ctype != 3:
        raise ValueError('expected an 8-bit palette PNG (got depth %r, '
                         'colour type %r)' % (depth, ctype))
    if interlace != 0:
        raise ValueError('interlaced PNGs are not supported')
    if not palette:
        raise ValueError('PNG has no PLTE chunk')
    raw = zlib.decompress(bytes(idat))
    return width, height, _unfilter(raw, width, height), palette


def read(path):
    """PNG file -> (width, height, rows of palette indices, palette)."""
    with open(path, 'rb') as f:
        return decode(f.read())
