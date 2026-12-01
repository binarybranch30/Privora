"""A small QR code encoder (byte mode, error correction level M, versions 1-10), drawn as SVG.

Standard library only, so the Policy Sandbox site gains no dependency. It follows ISO/IEC 18004:
Reed-Solomon error correction over GF(256), block interleaving, function patterns, the eight data
masks scored by the four penalty rules, and BCH-coded format and version information. Version 10 at
level M holds 213 bytes, which is plenty for a site address.
"""
from html import escape

# Version -> (error correction codewords per block, [(number of blocks, data codewords per block), ...]), level M.
_BLOCKS_M = {
    1: (10, [(1, 16)]),
    2: (16, [(1, 28)]),
    3: (26, [(1, 44)]),
    4: (18, [(2, 32)]),
    5: (24, [(2, 43)]),
    6: (16, [(4, 27)]),
    7: (18, [(4, 31)]),
    8: (22, [(2, 38), (2, 39)]),
    9: (22, [(3, 36), (2, 37)]),
    10: (26, [(4, 43), (1, 44)]),
}
_ALIGNMENT = {1: [], 2: [6, 18], 3: [6, 22], 4: [6, 26], 5: [6, 30], 6: [6, 34],
              7: [6, 22, 38], 8: [6, 24, 42], 9: [6, 26, 46], 10: [6, 28, 50]}
_FORMAT_BITS_M = 0b00
MAX_VERSION = max(_BLOCKS_M)


class QRError(ValueError):
    pass


def _data_capacity(version):
    _, groups = _BLOCKS_M[version]
    return sum(count * size for count, size in groups)


def _gf_multiply(x, y):
    z = 0
    for i in reversed(range(8)):
        z = (z << 1) ^ ((z >> 7) * 0x11D)
        z ^= ((y >> i) & 1) * x
    return z


def _rs_divisor(degree):
    result = [0] * (degree - 1) + [1]
    root = 1
    for _ in range(degree):
        for j in range(degree):
            result[j] = _gf_multiply(result[j], root)
            if j + 1 < degree:
                result[j] ^= result[j + 1]
        root = _gf_multiply(root, 0x02)
    return result


def _rs_remainder(data, divisor):
    result = [0] * len(divisor)
    for byte in data:
        factor = byte ^ result.pop(0)
        result.append(0)
        for i, coefficient in enumerate(divisor):
            result[i] ^= _gf_multiply(coefficient, factor)
    return result


def _codewords(payload, version):
    """Data bits for byte mode, padded to the version's capacity, then error correction, interleaved."""
    capacity = _data_capacity(version)
    count_bits = 8 if version <= 9 else 16
    bits = [0, 1, 0, 0] + [(len(payload) >> i) & 1 for i in reversed(range(count_bits))]
    for byte in payload:
        bits += [(byte >> i) & 1 for i in reversed(range(8))]
    if len(bits) > capacity * 8:
        raise QRError("Too long for this version")
    bits += [0] * min(4, capacity * 8 - len(bits))
    bits += [0] * (-len(bits) % 8)
    data = [int("".join(map(str, bits[i:i + 8])), 2) for i in range(0, len(bits), 8)]
    pad = 0xEC
    while len(data) < capacity:
        data.append(pad)
        pad ^= 0xEC ^ 0x11

    ec_length, groups = _BLOCKS_M[version]
    divisor = _rs_divisor(ec_length)
    blocks, offset = [], 0
    for count, size in groups:
        for _ in range(count):
            chunk = data[offset:offset + size]
            offset += size
            blocks.append((chunk, _rs_remainder(chunk, divisor)))
    longest = max(len(chunk) for chunk, _ in blocks)
    result = [chunk[i] for i in range(longest) for chunk, _ in blocks if i < len(chunk)]
    result += [ecc[i] for i in range(ec_length) for _, ecc in blocks]
    return result


class _Matrix:
    def __init__(self, version):
        self.version = version
        self.size = version * 4 + 17
        self.dark = [[False] * self.size for _ in range(self.size)]
        self.function = [[False] * self.size for _ in range(self.size)]

    def set(self, x, y, dark):
        self.dark[y][x] = dark
        self.function[y][x] = True

    def draw_function_patterns(self):
        size = self.size
        for i in range(size):
            self.set(6, i, i % 2 == 0)
            self.set(i, 6, i % 2 == 0)
        for cx, cy in ((3, 3), (size - 4, 3), (3, size - 4)):
            for dy in range(-4, 5):
                for dx in range(-4, 5):
                    x, y = cx + dx, cy + dy
                    if 0 <= x < size and 0 <= y < size:
                        self.set(x, y, max(abs(dx), abs(dy)) not in (2, 4))
        positions = _ALIGNMENT[self.version]
        last = len(positions) - 1
        for i, ax in enumerate(positions):
            for j, ay in enumerate(positions):
                if (i, j) in ((0, 0), (0, last), (last, 0)):
                    continue   # overlaps a finder pattern
                for dy in range(-2, 3):
                    for dx in range(-2, 3):
                        self.set(ax + dx, ay + dy, max(abs(dx), abs(dy)) != 1)
        self.draw_format(0)   # reserves the area; drawn for real once the mask is chosen
        if self.version >= 7:
            remainder = self.version
            for _ in range(12):
                remainder = (remainder << 1) ^ ((remainder >> 11) * 0x1F25)
            bits = self.version << 12 | remainder
            for i in range(18):
                dark = (bits >> i) & 1 == 1
                a, b = size - 11 + i % 3, i // 3
                self.set(a, b, dark)
                self.set(b, a, dark)

    def draw_format(self, mask):
        data = _FORMAT_BITS_M << 3 | mask
        remainder = data
        for _ in range(10):
            remainder = (remainder << 1) ^ ((remainder >> 9) * 0x537)
        bits = (data << 10 | remainder) ^ 0x5412
        bit = lambda i: (bits >> i) & 1 == 1   # noqa: E731
        size = self.size
        for i in range(6):
            self.set(8, i, bit(i))
        self.set(8, 7, bit(6))
        self.set(8, 8, bit(7))
        self.set(7, 8, bit(8))
        for i in range(9, 15):
            self.set(14 - i, 8, bit(i))
        for i in range(8):
            self.set(size - 1 - i, 8, bit(i))
        for i in range(8, 15):
            self.set(8, size - 15 + i, bit(i))
        self.set(8, size - 8, True)   # the dark module

    def draw_codewords(self, codewords):
        size, index, total = self.size, 0, len(codewords) * 8
        right = size - 1
        while right >= 1:
            if right == 6:
                right = 5
            upward = (right + 1) & 2 == 0
            for vertical in range(size):
                y = size - 1 - vertical if upward else vertical
                for x in (right, right - 1):
                    if not self.function[y][x] and index < total:
                        self.dark[y][x] = (codewords[index >> 3] >> (7 - (index & 7))) & 1 == 1
                        index += 1
            right -= 2

    def apply_mask(self, mask):
        test = _MASKS[mask]
        for y in range(self.size):
            for x in range(self.size):
                if not self.function[y][x] and test(x, y):
                    self.dark[y][x] = not self.dark[y][x]

    def penalty(self):
        size, dark, score = self.size, self.dark, 0
        lines = dark + [[dark[y][x] for y in range(size)] for x in range(size)]
        finder_like = ([True, False, True, True, True, False, True, False, False, False, False],
                       [False, False, False, False, True, False, True, True, True, False, True])
        for line in lines:
            run, previous = 0, None
            for module in line:
                if module == previous:
                    run += 1
                    if run == 5:
                        score += 3
                    elif run > 5:
                        score += 1
                else:
                    run, previous = 1, module
            for start in range(size - 10):
                if line[start:start + 11] in finder_like:
                    score += 40
        for y in range(size - 1):
            for x in range(size - 1):
                if dark[y][x] == dark[y][x + 1] == dark[y + 1][x] == dark[y + 1][x + 1]:
                    score += 3
        dark_count = sum(map(sum, dark))
        total = size * size
        score += (abs(dark_count * 20 - total * 10) + total - 1) // total * 10 - 10 if dark_count * 20 != total * 10 else 0
        return score


_MASKS = [
    lambda x, y: (x + y) % 2 == 0,
    lambda x, y: y % 2 == 0,
    lambda x, y: x % 3 == 0,
    lambda x, y: (x + y) % 3 == 0,
    lambda x, y: (x // 3 + y // 2) % 2 == 0,
    lambda x, y: x * y % 2 + x * y % 3 == 0,
    lambda x, y: (x * y % 2 + x * y % 3) % 2 == 0,
    lambda x, y: ((x + y) % 2 + x * y % 3) % 2 == 0,
]


def encode(text, *, mask=None):
    """The QR code for `text` as rows of booleans (True is dark), without the quiet zone."""
    payload = text.encode("utf-8")
    version = next((v for v in range(1, MAX_VERSION + 1)
                    if 4 + (8 if v <= 9 else 16) + 8 * len(payload) <= _data_capacity(v) * 8), None)
    if version is None:
        raise QRError(f"Text is too long for a QR code here ({len(payload)} bytes; at most 213)")
    codewords = _codewords(payload, version)
    best = None
    for candidate in ([mask] if mask is not None else range(8)):
        matrix = _Matrix(version)
        matrix.draw_function_patterns()
        matrix.draw_codewords(codewords)
        matrix.apply_mask(candidate)
        matrix.draw_format(candidate)
        score = matrix.penalty()
        if best is None or score < best[0]:
            best = (score, matrix)
    return best[1].dark


def svg(text, *, scale=8, border=4, label=None):
    """An SVG drawing of the QR code for `text`: one path of dark modules on a white square."""
    modules = encode(text)
    size = len(modules) + border * 2
    path = "".join(f"M{x + border},{y + border}h1v1h-1z" for y, row in enumerate(modules) for x, dark in enumerate(row) if dark)
    title = escape(label or text)
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {size} {size}" width="{size * scale}" height="{size * scale}" '
            f'role="img" aria-label="QR code for {title}" shape-rendering="crispEdges"><title>{title}</title>'
            f'<rect width="{size}" height="{size}" fill="#fff"/><path d="{path}" fill="#000"/></svg>')
