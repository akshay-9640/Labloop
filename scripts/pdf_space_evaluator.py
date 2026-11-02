"""Offline observations for public pypdf issue 3978; optional pinned pypdf source.

No downloads, credentials or model calls. Run in the pilot's OS sandbox.
PDF samples stay local; they are not redistributed in the source release.
"""
import argparse
import json
import sys
from io import BytesIO
from pathlib import Path


def evaluate(vendor, samples, phase):
    sys.path.insert(0, str(Path(vendor).resolve()))
    from pypdf import PdfReader, PdfWriter
    from pypdf.generic import ArrayObject, DecodedStreamObject, NumberObject
    from pypdf.generic._font import Font

    observations = []

    def check(name, expected, operation):
        try:
            actual = operation()
            passed = actual == expected
        except Exception as error:
            actual, passed = {'error': type(error).__name__}, False
        observations.append({'name': name, 'expected': expected,
                             'actual': actual, 'passed': passed})

    def extract(name, mode='plain'):
        return PdfReader(Path(samples) / name).pages[0].extract_text(extraction_mode=mode)

    def variant(width, mapped_space=False, mode='plain'):
        # The same five drawn CIDs and TJ gap; only an undrawn width changes.
        reader = PdfReader(Path(samples) / 'minimal_bug.pdf')
        page = reader.pages[0]
        font = page['/Resources']['/Font']['/F1'].get_object()
        font['/DescendantFonts'][0]['/W'][1][0] = NumberObject(width)
        if mapped_space:
            stream = font['/ToUnicode']
            data = stream.get_data().replace(b'5 beginbfchar', b'6 beginbfchar')
            data = data.replace(b'endbfchar', b'<0020> <0020>\nendbfchar')
            stream.set_data(data)
        writer = PdfWriter()
        writer.add_page(page)
        output = BytesIO()
        writer.write(output)
        output.seek(0)
        return PdfReader(output).pages[0].extract_text(extraction_mode=mode)

    if phase == 'search':
        check('reported_minimal_bug', 'abc de', lambda: extract('minimal_bug.pdf'))
        check('reported_minimal_control', 'abc de', lambda: extract('minimal_ok.pdf'))
        check('unused_cid_width_1200', 'abc de', lambda: variant(1200))
    else:
        # Declared before any model proposal. No validation feedback to planner.
        for mode in ('plain', 'layout'):
            for width in (1, 100, 280, 560, 801, 1200, 2000):
                check('unused_cid_width_%s_%s' % (width, mode), 'abc de',
                      lambda w=width, m=mode: variant(w, mode=m))
            # If CID32 really maps to a space, its declared width must be used.
            for width, expected in ((200, 'abc de'), (801, 'abcde'), (1200, 'abcde')):
                check('real_space_width_%s_%s' % (width, mode), expected,
                      lambda w=width, m=mode: variant(w, mapped_space=True, mode=m))
        sentence = ('Queries are parsed before they are planned. The quick brown fox jumps over '
                    'the lazy dog, and the parser does not care either way.')
        check('reported_real_document_words', sentence,
              lambda: ' '.join(extract('xetex_lato.pdf').split()))
        # Existing simple-font mapping and explicitly mapped CID spaces survive.
        for code in (32, 65, 99):
            check('explicit_cmap_space_%s' % code, chr(code),
                  lambda c=code: Font._get_space_char('utf-16-be', {chr(c): ' '}))
        check('simple_encoding_space', ' ', lambda: Font._get_space_char({32: ' '}, {}))
        check('nonstandard_encoding_space', 'A', lambda: Font._get_space_char({65: ' '}, {}))

    failed = sum(not x['passed'] for x in observations)
    return {'kind': 'pdf_space_measurements', 'phase': phase, 'checks': len(observations),
            'passed': len(observations) - failed, 'failed': failed, 'observations': observations}


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--vendor', required=True)
    parser.add_argument('--samples', required=True)
    parser.add_argument('--phase', choices=('search', 'validation'), required=True)
    args = parser.parse_args()
    print(json.dumps(evaluate(args.vendor, args.samples, args.phase), ensure_ascii=False))
