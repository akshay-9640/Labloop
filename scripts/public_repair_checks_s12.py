"""S12 checks for N09 (pypdf 4316) only; sandboxed worker, pinned Python 3.11.

Public phase: every previously known N09 check (S10 search+validation, S11 search+validation),
openly reused for disclosed engineering. Final phase: fresh checks written before any S12
request, with expected pixels from a small independent bit unpacker and palette lookup.
The frozen S10/S11 workers are loaded by path and not modified.
"""
import argparse
import importlib.util
import json
import sys
from pathlib import Path


def _load(name, file):
    spec = importlib.util.spec_from_file_location(name, str(Path(__file__).resolve().with_name(file)))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


s10 = _load('s10_checks', 'public_repair_checks.py')
s11 = _load('s11_checks', 'public_repair_checks_s11.py')


# ------------------------------------------------------------ independent oracle (no pypdf)
def samples(seed, count, bits):
    """Deterministic pseudo-random samples (LCG); independent of any library."""
    out, x = [], seed
    for _ in range(count):
        x = (1103515245 * x + 12345) % (1 << 31)
        out.append((x >> 16) % (1 << bits))
    return out


def pack(rows, bits):
    """Pack rows of samples MSB-first; each row padded to a whole byte (PDF rule)."""
    data = bytearray()
    for row in rows:
        acc = nbits = 0
        for s in row:
            acc, nbits = (acc << bits) | s, nbits + bits
            while nbits >= 8:
                nbits -= 8
                data.append((acc >> nbits) & 0xFF)
        if nbits:
            data.append((acc << (8 - nbits)) & 0xFF)
    return bytes(data)


def unpack(data, width, height, bits):
    """Independent row-padded unpacker: the inverse of pack()."""
    per_row = (width * bits + 7) // 8
    rows = []
    for y in range(height):
        chunk = data[y * per_row:(y + 1) * per_row]
        value = int.from_bytes(chunk, 'big') if chunk else 0
        total = per_row * 8
        rows.append([(value >> (total - bits * (x + 1))) & ((1 << bits) - 1) for x in range(width)])
    return rows


def gray(rows, bits):
    return [s * 255 // ((1 << bits) - 1) for row in rows for s in row]


def lookup(rows, palette):
    return [palette[s] for row in rows for s in row]


def case(seed, width, height, bits):
    rows = [samples(seed + y, width, bits) for y in range(height)]
    data = pack(rows, bits)
    assert unpack(data, width, height, bits) == rows  # oracle self-check
    return rows, data


def final():
    PdfReader, PdfWriter, g = s10._pdf()
    from pypdf.generic._image_xobject import _handle_flate
    dg, rgb = g.NameObject('/DeviceGray'), g.NameObject('/DeviceRGB')

    def img(bits, data, width, height, cs, compress):
        return s10._image(g, PdfWriter, PdfReader, data, bits, cs, width, height, compress)
    checks = []
    for bits in (2, 4):
        for width, height, seed in ((1, 3, 11), (5, 2, 23), (7, 1, 37), (9, 3, 41)):
            for compress in (False, True):
                rows, data = case(seed + bits, width, height, bits)
                name = 'final_gray_%dbit_%dx%d_%s' % (bits, width, height, 'flate' if compress else 'raw')
                checks.append((name, (lambda b=bits, d=data, w=width, h=height, c=compress, r=rows:
                                      s11.both(img(b, d, w, h, dg, c), ('P', 'L'), gray(r, b)))))
        rows, data = case(59 + bits, 6, 2, bits)
        checks.append(('final_handle_flate_gray_%dbit_palette' % bits, (lambda b=bits, d=data, r=rows:
                       s11.both(_handle_flate((6, 2), d, '%dbits' % b, '/DeviceGray', 1, '')[0], ('P',), gray(r, b)))))
    for bits, hival in ((2, 3), (4, 11)):
        palette = [((37 * i) % 256, (91 * i + 7) % 256, (13 * i + 200) % 256) for i in range(hival + 1)]
        table = g.ByteStringObject(bytes(c for color in palette for c in color))
        idx = g.ArrayObject([g.NameObject('/Indexed'), rgb, g.NumberObject(hival), table])
        rows = [[s % (hival + 1) for s in samples(71 + bits + y, 5, bits)] for y in range(2)]
        data = pack(rows, bits)
        checks.append(('final_control_indexed_%dbit_flate_palette' % bits, (lambda b=bits, d=data, i=idx, r=rows, p=palette:
                       s10.expect(list(img(b, d, 5, 2, i, True).convert('RGB').getdata()), lookup(r, p)))))
        gray_palette = [(17 * i) % 256 for i in range(hival + 1)]
        gidx = g.ArrayObject([g.NameObject('/Indexed'), dg, g.NumberObject(hival), g.ByteStringObject(bytes(gray_palette))])
        checks.append(('final_control_indexed_gray_base_%dbit_flate' % bits, (lambda b=bits, d=data, i=gidx, r=rows, p=gray_palette:
                       s10.expect(list(img(b, d, 5, 2, i, True).convert('L').getdata()), lookup(r, p)))))
    for bits in (2, 4):
        rows = [samples(83 + bits + y, 9, bits) for y in range(2)]  # 3 RGB pixels per row
        data = pack(rows, bits)
        want = [tuple(s * 255 // ((1 << bits) - 1) for s in row[3 * i:3 * i + 3]) for row in rows for i in range(3)]
        for compress in (False, True):
            checks.append(('final_control_rgb_%dbit_%s' % (bits, 'flate' if compress else 'raw'),
                           (lambda b=bits, d=data, c=compress, w=want: s11.both(img(b, d, 3, 2, rgb, c), ('RGB',), w, 'RGB'))))
    rows, data = case(97, 11, 2, 1)
    checks.append(('final_control_one_bit_11x2', lambda: s11.both(img(1, data, 11, 2, dg, False), ('1',), gray(rows, 1))))
    rows8 = [samples(101 + y, 5, 8) for y in range(2)]
    checks.append(('final_control_eight_bit_flate', lambda: s11.both(img(8, bytes(s for r in rows8 for s in r), 5, 2, dg, True), ('L',),
                                                                     [s for r in rows8 for s in r])))
    return checks


def public():
    out = []
    for prefix, fn in (('s11_', s11.n09), ('s10_', s10.n09)):
        for phase in ('search', 'validation'):
            out += [((prefix + name) if not name.startswith('s10_') else name, f) for name, f in fn(phase)]
    seen, unique = set(), []
    for name, f in out:
        if name not in seen:
            seen.add(name)
            unique.append((name, f))
    return unique


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--case', required=True, choices=('N09',))
    ap.add_argument('--phase', required=True, choices=('search', 'validation', 'upstream'))
    ap.add_argument('--code', required=True)
    ap.add_argument('--tools', required=True, nargs='+')
    ap.add_argument('--tests', nargs='*', default=[])
    args = ap.parse_args()
    sys.path[:0] = [args.code] + args.tools
    if args.phase == 'upstream':
        code, outcomes = s10.upstream(args.tests)
        print(json.dumps({'kind': 's10_upstream', 'case': 'N09', 'pytest_exit': code, 'tests': len(outcomes),
                          'passed': sum(v == 'passed' for v in outcomes.values()), 'outcomes': outcomes}, sort_keys=True))
        return
    results = s10.run_checks(public() if args.phase == 'search' else final())
    failed = sum(not r['ok'] for r in results)
    print(json.dumps({'kind': 's10_checks', 'case': 'N09', 'phase': args.phase, 'checks': len(results),
                      'passed': len(results) - failed, 'failed': failed, 'results': results}, sort_keys=True))


if __name__ == '__main__':
    main()
