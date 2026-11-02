"""S11 follow-up checks for N09 (pypdf 4316) and N10 (pypdf 4111); sandboxed worker, pinned Python 3.11.

Reuses the frozen S10 worker (loaded by path, unchanged) and adds the S11 public
requirements and new validation cases, written before any S11 model request.
"""
import argparse
import importlib.util
import json
import re
import sys
from io import BytesIO
from pathlib import Path

_spec = importlib.util.spec_from_file_location('s10_checks', str(Path(__file__).resolve().with_name('public_repair_checks.py')))
s10 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(s10)
expect = s10.expect


def both(img, mode_ok, values, convert='L'):
    got = (img.mode, list(img.convert(convert).getdata()))
    return got[0] in mode_ok and got[1] == values, 'expected mode in %r and %r, got %r' % (mode_ok, values, got)


def n09(phase):
    PdfReader, PdfWriter, g = s10._pdf()
    from pypdf.generic._image_xobject import _handle_flate
    gray, rgb = g.NameObject('/DeviceGray'), g.NameObject('/DeviceRGB')

    def img(bits, data, width=4, height=1, compress=False, cs=gray):
        return s10._image(g, PdfWriter, PdfReader, data, bits, cs, width, height, compress)
    GRAY = ('P', 'L')  # extracted gray images may be palette or grayscale; values must be gray levels
    rgb_data = bytes([0xF0, 0x00, 0xF0, 0x00, 0xFF, 0xFF])  # upstream test data: red, green / blue, white
    rgb_want = [(255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 255)]
    search = [
        ('two_bit_unfiltered_levels_and_mode', lambda: both(img(2, bytes([0b00011011])), GRAY, [0, 85, 170, 255])),
        ('four_bit_unfiltered_levels_and_mode', lambda: both(img(4, bytes([0x05, 0xAF])), GRAY, [0, 85, 170, 255])),
        ('contract_handle_flate_gray_stays_palette', lambda: both(
            _handle_flate((2, 2), bytes([0xF0, 0x0F]), '4bits', '/DeviceGray', 1, '')[0], ('P',), [255, 0, 0, 255])),
        ('control_contract_handle_flate_rgb', lambda: both(
            _handle_flate((2, 2), rgb_data, '4bits', '/DeviceRGB', 3, '')[0], ('RGB',), rgb_want, 'RGB')),
        ('control_eight_bit_mode_L', lambda: both(img(8, bytes([0, 85, 170, 255])), ('L',), [0, 85, 170, 255])),
        ('control_one_bit_mode_1', lambda: both(img(1, bytes([0b01010000])), ('1',), [0, 255, 0, 255])),
    ]
    idx = g.ArrayObject([g.NameObject('/Indexed'), rgb, g.NumberObject(3), g.ByteStringObject(bytes([255, 0, 0, 0, 255, 0, 0, 0, 255, 9, 9, 9]))])
    validation = [
        ('handle_flate_two_bit_gray_contract', lambda: both(
            _handle_flate((4, 1), bytes([0b00011011]), '2bits', '/DeviceGray', 1, '')[0], ('P',), [0, 85, 170, 255])),
        ('flate_two_bit_levels_and_mode', lambda: both(img(2, bytes([0b11100100]), compress=True), GRAY, [255, 170, 85, 0])),
        ('flate_four_bit_sixteen_levels', lambda: both(img(4, bytes([(2 * i) << 4 | (2 * i + 1) for i in range(8)]), width=16, compress=True),
                                                       GRAY, [17 * i for i in range(16)])),
        ('unfiltered_two_bit_padding', lambda: both(img(2, bytes([0b00011000, 0b11100000]), width=3, height=2), GRAY, [0, 85, 170, 255, 170, 0])),
        ('flate_four_bit_padding', lambda: both(img(4, bytes([0x0F, 0x50, 0xA5, 0xF0]), width=3, height=2, compress=True),
                                                GRAY, [0, 255, 85, 170, 85, 255])),
        ('control_rgb_four_bit_unfiltered', lambda: both(img(4, rgb_data, width=2, height=2, cs=rgb), ('RGB',), rgb_want, 'RGB')),
        ('control_rgb_four_bit_flate', lambda: both(img(4, rgb_data, width=2, height=2, cs=rgb, compress=True), ('RGB',), rgb_want, 'RGB')),
        ('control_indexed_two_bit_flate', lambda: expect(list(img(2, bytes([0b00011011]), cs=idx, compress=True).convert('RGB').getdata()),
                                                         [(255, 0, 0), (0, 255, 0), (0, 0, 255), (9, 9, 9)])),
        ('control_one_bit_odd_width_mode_1', lambda: both(img(1, bytes([0b10100000, 0b01000000]), width=3, height=2), ('1',), [255, 0, 255, 0, 255, 0])),
        ('control_eight_bit_flate_mode_L', lambda: both(img(8, bytes([9, 99, 199]), width=3, compress=True), ('L',), [9, 99, 199])),
    ] + [('s10_' + name, fn) for name, fn in s10.n09('validation')]
    return search if phase == 'search' else validation


def streams(data):
    return len(re.findall(rb'(?<![A-Za-z])stream\r?\n', data))  # independent count of stream objects in the file


def n10(phase):
    PdfReader, PdfWriter, g = s10._pdf()

    def source(parts, pages=3):
        w = PdfWriter()
        for i in range(1, pages + 1):
            page = w.add_blank_page(width=200, height=200)
            refs = []
            for data in parts(i):
                st = g.DecodedStreamObject()
                st.set_data(data)
                refs.append(w._add_object(st))
            page[g.NameObject('/Contents')] = g.ArrayObject(refs)
        out = BytesIO()
        w.write(out)
        return out.getvalue()

    def issue(i):
        return [b'q\n', b'0.5 0 0 0.5 0 %d cm\n0 0 100 100 re f\n' % (400 + i), b'Q\n0 0 %d 10 re f\n' % (10 + i)]

    def unshared(i):
        return [b'q\n%d 0 0 1 0 0 cm\n' % i, b'0 0 %d 5 re f\n' % (20 + i), b'Q\n%% page %d\n' % i]

    def expected(parts, pages=3):
        return [b'\n'.join(parts(i)).split() for i in range(1, pages + 1)]

    def transform(data, dedupe=True, order=None, pages=None):
        w = PdfWriter(clone_from=BytesIO(data))
        if dedupe:
            w.compress_identical_objects(remove_duplicates=True, remove_unreferenced=True)
        chosen = list(w.pages) if pages is None else [w.pages[i] for i in pages]
        for p in (reversed(chosen) if order == 'reverse' else chosen):
            p.compress_content_streams()
        out = BytesIO()
        w.write(out)
        raw = out.getvalue()
        return [p.get_contents().get_data().split() for p in PdfReader(BytesIO(raw)).pages], streams(raw)
    search = [(n, fn) for n, fn in s10.n10('search')] + [
        ('control_unshared_parts_released', lambda: expect(transform(source(unshared), dedupe=False), (expected(unshared), 3))),
    ]
    validation = [
        ('shared_part_released_after_last_user', lambda: expect(transform(source(issue)), (expected(issue), 3))),
        ('reverse_order_keeps_content_and_releases', lambda: expect(transform(source(issue), order='reverse'), (expected(issue), 3))),
        ('partial_compress_keeps_other_pages', lambda: expect(transform(source(issue), pages=[0])[0], expected(issue))),
        ('four_pages_two_shared_parts', lambda: expect(transform(source(lambda i: [b'q\n', b'0 0 %d 5 re f\n' % i, b'Q\n'], 4)),
                                                       (expected(lambda i: [b'q\n', b'0 0 %d 5 re f\n' % i, b'Q\n'], 4), 4))),
        ('control_unshared_four_pages_released', lambda: expect(transform(source(unshared, 4), dedupe=False), (expected(unshared, 4), 4))),
    ] + [('s10_' + name, fn) for name, fn in s10.n10('validation')]
    return search if phase == 'search' else validation


CASES = {'N09': n09, 'N10': n10}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--case', required=True, choices=sorted(CASES))
    ap.add_argument('--phase', required=True, choices=('search', 'validation', 'upstream'))
    ap.add_argument('--code', required=True)
    ap.add_argument('--tools', required=True, nargs='+')
    ap.add_argument('--tests', nargs='*', default=[])
    args = ap.parse_args()
    sys.path[:0] = [args.code] + args.tools
    if args.phase == 'upstream':
        code, outcomes = s10.upstream(args.tests)
        print(json.dumps({'kind': 's10_upstream', 'case': args.case, 'pytest_exit': code, 'tests': len(outcomes),
                          'passed': sum(v == 'passed' for v in outcomes.values()), 'outcomes': outcomes}, sort_keys=True))
        return
    results = s10.run_checks(CASES[args.case](args.phase))
    failed = sum(not r['ok'] for r in results)
    print(json.dumps({'kind': 's10_checks', 'case': args.case, 'phase': args.phase, 'checks': len(results),
                      'passed': len(results) - failed, 'failed': failed, 'results': results}, sort_keys=True))


if __name__ == '__main__':
    main()
