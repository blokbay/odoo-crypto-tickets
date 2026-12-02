# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl-3.0).
"""EVM addresses: EIP-55 checksum with Keccak-256 (no Odoo import, no extra library). Same rules as the Blokbay ticket plugins:
all lowercase or all uppercase addresses are accepted, mixed case must match the checksum, the zero address is refused."""
import re

_RC = [
    0x0000000000000001, 0x0000000000008082, 0x800000000000808A, 0x8000000080008000, 0x000000000000808B, 0x0000000080000001,
    0x8000000080008081, 0x8000000000008009, 0x000000000000008A, 0x0000000000000088, 0x0000000080008009, 0x000000008000000A,
    0x000000008000808B, 0x800000000000008B, 0x8000000000008089, 0x8000000000008003, 0x8000000000008002, 0x8000000000000080,
    0x000000000000800A, 0x800000008000000A, 0x8000000080008081, 0x8000000000008080, 0x0000000080000001, 0x8000000080008008,
]
_ROT = [[0, 36, 3, 41, 18], [1, 44, 10, 45, 2], [62, 6, 43, 15, 61], [28, 55, 25, 21, 56], [27, 20, 39, 8, 14]]
_M = (1 << 64) - 1
ADDRESS_RE = re.compile(r'^0x[0-9a-fA-F]{40}$')


def _rotl(v, n):
    return ((v << n) | (v >> (64 - n))) & _M if n else v


def _permute(a):
    for rc in _RC:
        c = [a[x][0] ^ a[x][1] ^ a[x][2] ^ a[x][3] ^ a[x][4] for x in range(5)]
        d = [c[(x - 1) % 5] ^ _rotl(c[(x + 1) % 5], 1) for x in range(5)]
        a = [[a[x][y] ^ d[x] for y in range(5)] for x in range(5)]
        b = [[0] * 5 for _ in range(5)]
        for x in range(5):
            for y in range(5):
                b[y][(2 * x + 3 * y) % 5] = _rotl(a[x][y], _ROT[x][y])
        a = [[b[x][y] ^ ((~b[(x + 1) % 5][y]) & b[(x + 2) % 5][y]) for y in range(5)] for x in range(5)]
        a[0][0] ^= rc
    return a


def keccak256(data):
    """ Keccak-256 as used by Ethereum (padding 0x01, not SHA3-256), as 64 hex characters. """
    rate = 136
    data = bytes(data)
    pad = rate - len(data) % rate
    data += b'\x81' if pad == 1 else b'\x01' + b'\x00' * (pad - 2) + b'\x80'
    a = [[0] * 5 for _ in range(5)]
    for off in range(0, len(data), rate):
        block = data[off:off + rate]
        for i in range(rate // 8):
            a[i % 5][i // 5] ^= int.from_bytes(block[i * 8:i * 8 + 8], 'little')
        a = _permute(a)
    out = b''.join(a[i % 5][i // 5].to_bytes(8, 'little') for i in range(4))
    return out.hex()


def checksum(address):
    low = address[2:].lower()
    h = keccak256(low.encode())
    return '0x' + ''.join(c.upper() if c.isalpha() and int(h[i], 16) >= 8 else c for i, c in enumerate(low))


def normalize(value):
    s = value.strip() if isinstance(value, str) else ''
    if not ADDRESS_RE.match(s) or not s[2:].strip('0'):
        return ''
    summed = checksum(s)
    hexpart = s[2:]
    mixed = re.search('[a-f]', hexpart) and re.search('[A-F]', hexpart)
    if mixed and summed != s:
        return ''
    return summed


def problem(value):
    """ '' when valid, otherwise empty, format, zero or checksum. """
    s = value.strip() if isinstance(value, str) else ''
    if not s:
        return 'empty'
    if not ADDRESS_RE.match(s):
        return 'format'
    if not s[2:].strip('0'):
        return 'zero'
    return '' if normalize(s) else 'checksum'


def same(a, b):
    return bool(a) and str(a).lower() == str(b or '').lower()
