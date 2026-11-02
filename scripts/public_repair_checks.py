"""S10 independent checks for nine public dateutil/pypdf issues (sandboxed worker).

Runs under the optional pinned Python 3.11 inside the S10 OS sandbox. Inputs are
generated in memory; expected values are explicit numbers, dates, pixels or
tokens, never the patched library's own claim. Prints one JSON object.
Written by Claude for S10 before any model proposal; criteria are frozen by plan hash.
"""
import argparse
import calendar
import datetime as dt
import json
import signal
import sys
from io import BytesIO

CHECK_SECONDS = 4


class Timeout(Exception):
    pass


def _alarm(*_):
    raise Timeout('check exceeded %ss' % CHECK_SECONDS)


def run_checks(checks):
    results = []
    signal.signal(signal.SIGALRM, _alarm)
    for name, fn in checks:
        signal.alarm(CHECK_SECONDS)
        try:
            detail = fn()
            ok, detail = (detail, '') if isinstance(detail, bool) else detail
        except Timeout as error:
            ok, detail = False, str(error)
        except Exception as error:  # a crash is a failed check, not an evaluator error
            ok, detail = False, '%s: %s' % (type(error).__name__, str(error)[:200])
        finally:
            signal.alarm(0)
        results.append({'name': name, 'ok': bool(ok), 'detail': str(detail)[:300]})
    return results


def expect(actual, expected):
    return actual == expected, 'expected %r, got %r' % (expected, actual)


def outcome(fn):
    try:
        return ('value', fn())
    except Exception as error:
        return ('error', type(error).__name__)


def raises(fn, kinds=(ValueError,)):
    try:
        value = fn()
    except kinds:
        return True, 'rejected'
    return False, 'accepted: %r' % (value,)


# ---------------------------------------------------------------- dateutil
def n01(phase):
    from dateutil import tz
    jan, jul = dt.datetime(2026, 1, 15, 12), dt.datetime(2026, 7, 15, 12)

    def off(s, when=jan):
        return int(tz.tzstr(s).utcoffset(when).total_seconds())
    search = [
        ('seconds_east_LMT-0:14:44', lambda: expect(off('LMT-0:14:44'), 884)),
        ('seconds_west_AAA0:17:15', lambda: expect(off('AAA0:17:15'), -1035)),
        ('control_hours_EST+5', lambda: expect(off('EST+5'), -18000)),
    ]
    validation = [
        ('dst_form_std_seconds_jan', lambda: expect(off('AAA0:17:15BBB,M3.2.0,M11.1.0'), -1035)),
        ('dst_form_default_dst_jul', lambda: expect(off('AAA0:17:15BBB,M3.2.0,M11.1.0', jul), -1035 + 3600)),
        ('dst_offset_seconds_jul', lambda: expect(off('AAA5BBB-6:44:30,M3.2.0/2,M11.1.0/2', jul), 6 * 3600 + 44 * 60 + 30)),
        ('dst_offset_seconds_std_jan', lambda: expect(off('AAA5BBB-6:44:30,M3.2.0/2,M11.1.0/2'), -18000)),
        ('seconds_with_plus_sign', lambda: expect(off('XYZ+1:02:03'), -3723)),
        ('two_digit_hour_seconds', lambda: expect(off('XYZ-10:00:05'), 36005)),
        ('control_minutes_JST-9', lambda: expect(off('JST-9'), 32400)),
        ('control_hh_mm_IST-5:30', lambda: expect(off('IST-5:30'), 19800)),
        ('control_EST5EDT_jul', lambda: expect(off('EST5EDT,M3.2.0,M11.1.0', jul), -14400)),
        ('control_EST5EDT_jan', lambda: expect(off('EST5EDT,M3.2.0,M11.1.0'), -18000)),
        ('reject_four_offset_fields', lambda: raises(lambda: tz.tzstr('LMT-0:14:44:10'))),
        ('reject_trailing_colon', lambda: raises(lambda: tz.tzstr('LMT-0:14:'))),
    ]
    return search if phase == 'search' else validation


def n02(phase):
    from dateutil.rrule import rrulestr
    east = dt.timezone(dt.timedelta(hours=-5))
    want = [dt.datetime(2026, 1, d, 9, tzinfo=east) for d in (1, 2)]

    def parse(parms, tzids={'America/New_York': east}, **kw):
        return list(rrulestr('DTSTART;' + parms + ':20260101T090000\r\nRRULE:FREQ=DAILY;COUNT=2\r\n', tzids=tzids, **kw))

    def aware(values):
        return [v.utcoffset() for v in values] == [dt.timedelta(hours=-5)] * 2 and values == want, 'got %r' % (values,)
    search = [
        ('tzid_before_value', lambda: aware(parse('TZID=America/New_York;VALUE=DATE-TIME'))),
        ('control_value_before_tzid', lambda: aware(parse('VALUE=DATE-TIME;TZID=America/New_York'))),
        ('control_tzid_only', lambda: aware(parse('TZID=America/New_York'))),
    ]
    other = dt.timezone(dt.timedelta(hours=3))
    validation = [
        ('callable_lookup', lambda: aware(parse('TZID=America/New_York;VALUE=DATE-TIME', tzids=lambda name: east if name == 'America/New_York' else None))),
        ('forceset_unfold', lambda: aware(list(rrulestr('DTSTART;TZID=America/New_York;VALUE=DATE-TIME:20260101T090000\r\nRRULE:FREQ=DAILY;COUNT=2\r\n',
                                                        tzids={'America/New_York': east}, forceset=True, unfold=True)))),
        ('lowercase_zone_name', lambda: expect(parse('TZID=Europe/x;VALUE=DATE-TIME', tzids={'Europe/x': other})[0].utcoffset(), dt.timedelta(hours=3))),
        ('same_utc_instants_both_orders', lambda: expect(
            [v.astimezone(dt.timezone.utc) for v in parse('TZID=America/New_York;VALUE=DATE-TIME')],
            [v.astimezone(dt.timezone.utc) for v in parse('VALUE=DATE-TIME;TZID=America/New_York')])),
        ('exdate_tzid_before_value', lambda: expect(list(rrulestr(
            'DTSTART;TZID=America/New_York:20260101T090000\r\nRRULE:FREQ=DAILY;COUNT=3\r\n'
            'EXDATE;TZID=America/New_York;VALUE=DATE-TIME:20260102T090000\r\n', tzids={'America/New_York': east}, forceset=True)),
            [dt.datetime(2026, 1, 1, 9, tzinfo=east), dt.datetime(2026, 1, 3, 9, tzinfo=east)])),
        ('control_date_value_naive', lambda: expect(list(rrulestr('DTSTART;VALUE=DATE:20260101\r\nRRULE:FREQ=DAILY;COUNT=2\r\n')),
                                                    [dt.datetime(2026, 1, 1), dt.datetime(2026, 1, 2)])),
        ('control_duplicate_value_rejected', lambda: raises(lambda: parse('VALUE=DATE-TIME;VALUE=DATE-TIME;TZID=America/New_York'))),
        ('control_unsupported_parm_rejected', lambda: raises(lambda: parse('FOO=BAR'))),
    ]
    return search if phase == 'search' else validation


def n03(phase):
    from dateutil.rrule import rrulestr
    start = dt.datetime(2026, 1, 1)
    two = [dt.datetime(2026, 1, 1), dt.datetime(2026, 1, 2)]

    def run(text, **kw):
        return list(rrulestr(text, dtstart=start, unfold=True, **kw))
    search = [
        ('htab_fold', lambda: expect(run('RRULE:FREQ=DAILY;\r\n\tCOUNT=2'), two)),
        ('control_space_fold', lambda: expect(run('RRULE:FREQ=DAILY;\r\n COUNT=2'), two)),
        ('control_unfolded', lambda: expect(run('RRULE:FREQ=DAILY;COUNT=2'), two)),
    ]
    validation = [
        ('multiple_htab_folds', lambda: expect(run('RRULE:FREQ=DAI\r\n\tLY;CO\r\n\tUNT=2'), two)),
        ('mixed_space_and_htab', lambda: expect(run('RRULE:FREQ=WEEK\r\n LY;COUNT\r\n\t=3'),
                                               [dt.datetime(2026, 1, 1), dt.datetime(2026, 1, 8), dt.datetime(2026, 1, 15)])),
        ('htab_fold_lf_only', lambda: expect(run('RRULE:FREQ=DAILY;\n\tCOUNT=2'), two)),
        ('htab_fold_in_dtstart', lambda: expect(list(rrulestr('DTSTART:2026010\r\n\t1T090000\r\nRRULE:FREQ=DAILY;COUNT=2', unfold=True)),
                                               [dt.datetime(2026, 1, 1, 9), dt.datetime(2026, 1, 2, 9)])),
        ('htab_fold_forceset', lambda: expect(list(rrulestr('DTSTART:20260101T000000\r\nRRULE:FREQ=DAILY;\r\n\tCOUNT=2', unfold=True, forceset=True)), two)),
        ('double_htab_same_as_double_space', lambda: expect(outcome(lambda: run('RRULE:FREQ=DAILY;\r\n\t\tCOUNT=2')),
                                                           outcome(lambda: run('RRULE:FREQ=DAILY;\r\n  COUNT=2')))),
        ('control_two_rules', lambda: expect(len(run('RRULE:FREQ=DAILY;COUNT=2\r\nRRULE:FREQ=DAILY;COUNT=1;INTERVAL=5', forceset=True)), 2)),
        ('control_malformed_line_rejected', lambda: raises(lambda: run('RRULE:FREQ=DAILY;COUNT=2\r\nGARBAGE'))),
        ('control_no_unfold_htab_rejected', lambda: raises(lambda: list(rrulestr('RRULE:FREQ=DAILY;\r\n\tCOUNT=2', dtstart=start)))),
    ]
    return search if phase == 'search' else validation


def n04(phase):
    from dateutil.rrule import rrule, rrulestr, DAILY, MONTHLY, WEEKLY, YEARLY

    def prompt_reject(make):
        # Rejection may happen at construction or first iteration; either is prompt.
        def go():
            r = make()
            return list(r)
        return raises(go)
    reported = 'DTSTART:20221205T210000Z\nRRULE:FREQ=MONTHLY;INTERVAL=0;BYHOUR=0;BYDAY=MO;BYMONTHDAY=1;UNTIL=20261231T200000Z'
    s = dt.datetime(2026, 1, 31)
    search = [
        ('reported_rule_rejected_promptly', lambda: prompt_reject(lambda: rrulestr(reported))),
        ('zero_interval_constructor_rejected', lambda: prompt_reject(lambda: rrule(MONTHLY, interval=0, dtstart=s, until=dt.datetime(2026, 6, 1)))),
        ('control_interval_2', lambda: expect(list(rrule(MONTHLY, interval=2, count=3, dtstart=dt.datetime(2026, 1, 5))),
                                              [dt.datetime(2026, 1, 5), dt.datetime(2026, 3, 5), dt.datetime(2026, 5, 5)])),
    ]
    validation = [
        ('zero_interval_with_count_rejected', lambda: prompt_reject(lambda: rrule(DAILY, interval=0, count=3, dtstart=s))),
        ('zero_interval_yearly_string_rejected', lambda: prompt_reject(lambda: rrulestr('DTSTART:20260101T000000\nRRULE:FREQ=YEARLY;INTERVAL=0;UNTIL=20300101T000000'))),
        ('zero_interval_weekly_rejected', lambda: prompt_reject(lambda: rrule(WEEKLY, interval=0, dtstart=s, byweekday=0, until=dt.datetime(2027, 1, 1)))),
        ('control_default_interval', lambda: expect(list(rrule(DAILY, count=3, dtstart=s)),
                                                    [dt.datetime(2026, 1, 31), dt.datetime(2026, 2, 1), dt.datetime(2026, 2, 2)])),
        ('control_interval_1_explicit', lambda: expect(list(rrule(YEARLY, interval=1, count=2, dtstart=s)),
                                                       [dt.datetime(2026, 1, 31), dt.datetime(2027, 1, 31)])),
        ('control_weekly_interval_3', lambda: expect(list(rrulestr('DTSTART:20260105T000000\nRRULE:FREQ=WEEKLY;INTERVAL=3;COUNT=3')),
                                                     [dt.datetime(2026, 1, 5), dt.datetime(2026, 1, 26), dt.datetime(2026, 2, 16)])),
        ('control_monthly_byday_bymonthday', lambda: expect(list(rrulestr('DTSTART:20260101T000000\nRRULE:FREQ=MONTHLY;BYDAY=MO;BYMONTHDAY=1;COUNT=2')),
                                                            [dt.datetime(2026, 6, 1), dt.datetime(2027, 2, 1)])),
        ('control_until_string', lambda: expect(len(list(rrulestr('DTSTART:20260101T000000\nRRULE:FREQ=DAILY;INTERVAL=10;UNTIL=20260201T000000'))), 4)),
    ]
    return search if phase == 'search' else validation


def month_days(year, month):
    return [dt.date(year, month, d) for d in range(1, calendar.monthrange(year, month)[1] + 1)]


def nth(days, weekday, n):
    same = [d for d in days if d.weekday() == weekday]
    if not -len(same) <= n <= len(same) or n == 0:
        return None
    return same[n - 1] if n > 0 else same[n]


def reference_byday(start, count, plain, ordinal, yearly_months=None, monthdays=None):
    """Independent RFC 5545 BYDAY enumerator: each value selects days on its own (union)."""
    out, year, month = [], start.year, start.month
    while len(out) < count and year < start.year + 30:
        months = yearly_months if yearly_months else [month]
        for m in months:
            days = month_days(year, m)
            chosen = {d for d in days if d.weekday() in plain}
            chosen |= {x for x in (nth(days, wd, n) for n, wd in ordinal) if x}
            if monthdays:
                chosen = {d for d in chosen if d.day in monthdays}
            out += sorted(d for d in chosen if d >= start)
        if yearly_months:
            year += 1
        else:
            month += 1
            if month > 12:
                year, month = year + 1, 1
    return [dt.datetime(d.year, d.month, d.day) for d in out[:count]]


def n05(phase):
    from dateutil.rrule import rrule, rrulestr, MONTHLY, YEARLY, MO, TU, FR, SU
    start = dt.date(2024, 1, 1)

    def got(rule, n):
        return list(rrulestr('DTSTART:20240101T000000\nRRULE:' + rule))[:n]
    search = [
        ('monthly_MO_1FR_union', lambda: expect(got('FREQ=MONTHLY;COUNT=10;BYDAY=MO,1FR', 10), reference_byday(start, 10, {0}, [(1, 4)]))),
        ('monthly_FR_1FR_every_friday', lambda: expect(got('FREQ=MONTHLY;COUNT=8;BYDAY=FR,1FR', 8), reference_byday(start, 8, {4}, [(1, 4)]))),
        ('control_plain_only', lambda: expect(got('FREQ=MONTHLY;COUNT=8;BYDAY=MO,FR', 8), reference_byday(start, 8, {0, 4}, []))),
        ('control_ordinal_only', lambda: expect(got('FREQ=MONTHLY;COUNT=4;BYDAY=1FR', 4), reference_byday(start, 4, set(), [(1, 4)]))),
    ]
    validation = [
        ('monthly_last_friday_plus_tuesdays', lambda: expect(got('FREQ=MONTHLY;COUNT=12;BYDAY=TU,-1FR', 12), reference_byday(start, 12, {1}, [(-1, 4)]))),
        ('yearly_bymonth_SU_1MO', lambda: expect(got('FREQ=YEARLY;COUNT=7;BYMONTH=1;BYDAY=SU,1MO', 7), reference_byday(start, 7, {6}, [(1, 0)], yearly_months=[1]))),
        ('constructor_form', lambda: expect(list(rrule(MONTHLY, count=10, dtstart=dt.datetime(2024, 1, 1), byweekday=(MO, FR(1)))),
                                            reference_byday(start, 10, {0}, [(1, 4)]))),
        ('with_bymonthday_filter', lambda: expect(got('FREQ=MONTHLY;COUNT=6;BYDAY=MO,1FR;BYMONTHDAY=1,2,3,4,5,6,7', 6),
                                                  reference_byday(start, 6, {0}, [(1, 4)], monthdays=set(range(1, 8))))),
        ('two_ordinals_one_plain', lambda: expect(got('FREQ=MONTHLY;COUNT=10;BYDAY=2TU,-1SU,FR', 10), reference_byday(start, 10, {4}, [(2, 1), (-1, 6)]))),
        ('control_yearly_ordinal_only', lambda: expect(list(rrule(YEARLY, count=3, dtstart=dt.datetime(2024, 1, 1), bymonth=1, byweekday=SU(1))),
                                                       reference_byday(start, 3, set(), [(1, 6)], yearly_months=[1]))),
        ('control_weekly_plain', lambda: expect(list(rrulestr('DTSTART:20240101T000000\nRRULE:FREQ=WEEKLY;COUNT=4;BYDAY=TU,TH')),
                                                [dt.datetime(2024, 1, 2), dt.datetime(2024, 1, 4), dt.datetime(2024, 1, 9), dt.datetime(2024, 1, 11)])),
        ('control_bysetpos', lambda: expect(list(rrule(MONTHLY, count=3, dtstart=dt.datetime(2024, 1, 1), byweekday=(MO, TU), bysetpos=-1)),
                                            [dt.datetime(2024, 1, 30), dt.datetime(2024, 2, 27), dt.datetime(2024, 3, 26)])),
    ]
    return search if phase == 'search' else validation


# ---------------------------------------------------------------- pypdf
def _pdf():
    from pypdf import PdfReader, PdfWriter
    from pypdf import generic as g
    return PdfReader, PdfWriter, g


def n06(phase):
    PdfReader, PdfWriter, g = _pdf()
    from pypdf.annotations import Highlight

    def source(n=1):
        w = PdfWriter()
        w.add_blank_page(100, 100)
        for k in range(n):
            qp = g.ArrayObject(g.FloatObject(v + k) for v in (10, 10, 20, 10, 20, 20, 10, 20))
            w.add_annotation(0, Highlight(rect=(10 + k, 10, 20 + k, 20), quad_points=qp))
        data = BytesIO()
        w.write(data)
        return PdfReader(data).pages[0]

    def merge(prepare, n=1):
        w = PdfWriter()
        target = w.add_blank_page(100, 100)
        prepare(w, target)
        target.merge_page(source(n))
        return w, target

    def annots(page):
        value = page.get('/Annots')
        value = value.get_object() if value is not None else None
        if not isinstance(value, list):
            return None
        return [(str(a.get_object()['/Subtype']), [float(x) for x in a.get_object()['/Rect']]) for a in value]

    def set_null(w, t):
        t[g.NameObject('/Annots')] = g.NullObject()

    def set_empty(w, t):
        t[g.NameObject('/Annots')] = g.ArrayObject()

    def set_indirect_null(w, t):
        t[g.NameObject('/Annots')] = w._add_object(g.NullObject())

    def set_existing(w, t):
        from pypdf.annotations import Text
        w.add_annotation(t, Text(rect=(50, 50, 60, 60), text='keep'))
    one = [('/Highlight', [10.0, 10.0, 20.0, 20.0])]
    search = [
        ('null_annots_receive_highlight', lambda: expect(annots(merge(set_null)[1]), one)),
        ('control_missing_annots', lambda: expect(annots(merge(lambda w, t: None)[1]), one)),
        ('control_existing_annots', lambda: expect(annots(merge(set_existing)[1]), [('/Text', [50.0, 50.0, 60.0, 60.0])] + one)),
    ]

    def roundtrip(prepare, n=1):
        w, _ = merge(prepare, n)
        out = BytesIO()
        w.write(out)
        return annots(PdfReader(out).pages[0])
    validation = [
        ('null_roundtrip_geometry', lambda: expect(roundtrip(set_null), one)),
        ('null_two_highlights_in_order', lambda: expect(roundtrip(set_null, 2), [('/Highlight', [10.0, 10.0, 20.0, 20.0]), ('/Highlight', [11.0, 10.0, 21.0, 20.0])])),
        ('indirect_null_annots', lambda: expect(roundtrip(set_indirect_null), one)),
        ('empty_array_annots', lambda: expect(roundtrip(set_empty), one)),
        ('control_existing_roundtrip', lambda: expect(roundtrip(set_existing), [('/Text', [50.0, 50.0, 60.0, 60.0])] + one)),
        ('control_missing_roundtrip', lambda: expect(roundtrip(lambda w, t: None), one)),
        ('control_source_without_annots_keeps_target', lambda: expect(
            annots(_merge_plain(PdfReader, PdfWriter, g, set_existing)), [('/Text', [50.0, 50.0, 60.0, 60.0])])),
    ]
    return search if phase == 'search' else validation


def _merge_plain(PdfReader, PdfWriter, g, prepare):
    src = PdfWriter()
    src.add_blank_page(100, 100)
    data = BytesIO()
    src.write(data)
    w = PdfWriter()
    t = w.add_blank_page(100, 100)
    prepare(w, t)
    t.merge_page(PdfReader(data).pages[0])
    return t


def _image(g, PdfWriter, PdfReader, data, bits, cs, width, height=1, compress=False, extra=None):
    image = g.DecodedStreamObject()
    image.set_data(data)
    image.update({g.NameObject('/Type'): g.NameObject('/XObject'), g.NameObject('/Subtype'): g.NameObject('/Image'),
                  g.NameObject('/Width'): g.NumberObject(width), g.NameObject('/Height'): g.NumberObject(height),
                  g.NameObject('/BitsPerComponent'): g.NumberObject(bits), g.NameObject('/ColorSpace'): cs})
    if extra:
        image.update(extra)
    if compress:
        image = image.flate_encode()
    w = PdfWriter()
    page = w.add_blank_page(20, 20)
    page[g.NameObject('/Resources')] = g.DictionaryObject({g.NameObject('/XObject'): g.DictionaryObject({g.NameObject('/Im0'): w._add_object(image)})})
    out = BytesIO()
    w.write(out)
    return PdfReader(out).pages[0].images[0].image


def n08(phase):
    PdfReader, PdfWriter, g = _pdf()
    rgb_table = b'\xff\x00\x00\x00\xff\x00\x00\x00\xff'
    palette = [(255, 0, 0), (0, 255, 0), (0, 0, 255)]

    def indexed(base='/DeviceRGB', hival=2, table=rgb_table):
        return g.ArrayObject([g.NameObject('/Indexed'), g.NameObject(base), g.NumberObject(hival), g.ByteStringObject(table)])

    def pixels(data, compress=False, cs=None, width=3, height=1, bits=8, mode='RGB'):
        img = _image(g, PdfWriter, PdfReader, data, bits, cs if cs is not None else indexed(), width, height, compress)
        return list(img.convert(mode).getdata())

    def lookup(indices, table=palette):  # independent palette lookup
        return [table[i] for i in indices]
    search = [
        ('unfiltered_indexed_rgb', lambda: expect(pixels(bytes([0, 1, 2])), lookup([0, 1, 2]))),
        ('control_flate_indexed_rgb', lambda: expect(pixels(bytes([0, 1, 2]), compress=True), lookup([0, 1, 2]))),
        ('control_unfiltered_devicergb', lambda: expect(pixels(bytes([255, 0, 0, 0, 255, 0, 0, 0, 255]), cs=g.NameObject('/DeviceRGB')), palette)),
    ]
    gray_table = bytes([0, 128, 255])

    def inline_pixels():
        w = PdfWriter()
        page = w.add_blank_page(20, 20)
        page[g.NameObject('/Resources')] = g.DictionaryObject({g.NameObject('/ColorSpace'): g.DictionaryObject({g.NameObject('/CS0'): indexed()})})
        content = g.DecodedStreamObject()
        content.set_data(b'q 3 0 0 1 0 0 cm BI /W 3 /H 1 /BPC 8 /CS /CS0 ID \x02\x00\x01 EI Q')
        page[g.NameObject('/Contents')] = w._add_object(content)
        out = BytesIO()
        w.write(out)
        return list(PdfReader(out).pages[0].images[0].image.convert('RGB').getdata())
    validation = [
        ('unfiltered_reordered_indices', lambda: expect(pixels(bytes([2, 2, 0, 1, 0, 1]), width=3, height=2), lookup([2, 2, 0, 1, 0, 1]))),
        ('unfiltered_matches_flate_equivalent', lambda: expect(pixels(bytes([1, 0, 2])), pixels(bytes([1, 0, 2]), compress=True))),
        ('unfiltered_indexed_gray_base', lambda: expect(pixels(bytes([0, 1, 2]), cs=indexed('/DeviceGray', 2, gray_table), mode='L'), [0, 128, 255])),
        ('inline_image_named_indexed_cs', lambda: expect(inline_pixels(), lookup([2, 0, 1]))),
        ('control_unfiltered_devicegray', lambda: expect(pixels(bytes([0, 128, 255]), cs=g.NameObject('/DeviceGray'), mode='L'), [0, 128, 255])),
        ('control_flate_indexed_reordered', lambda: expect(pixels(bytes([2, 1, 0]), compress=True), lookup([2, 1, 0]))),
    ]
    return search if phase == 'search' else validation


def n09(phase):
    PdfReader, PdfWriter, g = _pdf()
    gray = g.NameObject('/DeviceGray')

    def values(bits, data, width=4, height=1, compress=False):
        img = _image(g, PdfWriter, PdfReader, data, bits, gray, width, height, compress)
        return list(img.convert('L').getdata())
    search = [
        ('two_bit_four_levels', lambda: expect(values(2, bytes([0b00011011])), [0, 85, 170, 255])),
        ('four_bit_four_levels', lambda: expect(values(4, bytes([0x05, 0xAF])), [0, 85, 170, 255])),
        ('control_eight_bit', lambda: expect(values(8, bytes([0, 85, 170, 255])), [0, 85, 170, 255])),
        ('control_one_bit', lambda: expect(values(1, bytes([0b01010000])), [0, 255, 0, 255])),
    ]
    validation = [
        ('two_bit_flate', lambda: expect(values(2, bytes([0b11100100]), compress=True), [255, 170, 85, 0])),
        ('four_bit_flate', lambda: expect(values(4, bytes([0xF0, 0x5A]), compress=True), [255, 0, 85, 170])),
        ('four_bit_all_sixteen_levels', lambda: expect(values(4, bytes([(2 * i) << 4 | (2 * i + 1) for i in range(8)]), width=16),
                                                       [17 * i for i in range(16)])),
        ('two_bit_odd_width_row_padding', lambda: expect(values(2, bytes([0b00011000, 0b11100000]), width=3, height=2), [0, 85, 170, 255, 170, 0])),
        ('four_bit_odd_width_row_padding', lambda: expect(values(4, bytes([0x0F, 0x50, 0xA5, 0xF0]), width=3, height=2), [0, 255, 85, 170, 85, 255])),
        ('control_one_bit_odd_width', lambda: expect(values(1, bytes([0b10100000, 0b01000000]), width=3, height=2), [255, 0, 255, 0, 255, 0])),
        ('control_eight_bit_flate', lambda: expect(values(8, bytes([9, 99, 199]), width=3, compress=True), [9, 99, 199])),
    ]
    return search if phase == 'search' else validation


def n10(phase):
    PdfReader, PdfWriter, g = _pdf()

    def source(parts_for_page, pages=3):
        w = PdfWriter()
        for i in range(1, pages + 1):
            page = w.add_blank_page(width=595, height=842)
            refs = []
            for data in parts_for_page(i):
                s = g.DecodedStreamObject()
                s.set_data(data)
                refs.append(w._add_object(s))
            page[g.NameObject('/Contents')] = g.ArrayObject(refs)
        out = BytesIO()
        w.write(out)
        return out.getvalue()

    def issue_parts(i):
        return [b'q\n', b'0.5 0 0 0.5 0 %d cm\n0 0 100 100 re f\n' % (400 + i), b'Q\n0 0 %d 10 re f\n' % (10 + i)]

    def shared_two(i):
        return [b'q\n', b'0 0 %d 5 re f\n' % (20 + i), b'Q\n']

    def tokens(page):
        return page.get_contents().get_data().split()  # independent whitespace tokenizer

    def expected(parts_for_page, pages=3):
        return [b'\n'.join(parts_for_page(i)).split() for i in range(1, pages + 1)]

    def transform(data, dedupe_first=True, compress=True):
        w = PdfWriter(clone_from=BytesIO(data))
        if dedupe_first:
            w.compress_identical_objects(remove_duplicates=True, remove_unreferenced=True)
        if compress:
            for p in w.pages:
                p.compress_content_streams()
        if not dedupe_first:
            w.compress_identical_objects(remove_duplicates=True, remove_unreferenced=True)
        out = BytesIO()
        w.write(out)
        return [tokens(p) for p in PdfReader(out).pages]

    def balanced(pages):
        for toks in pages:
            depth = 0
            for t in toks:
                depth += (t == b'q') - (t == b'Q')
                if depth < 0:
                    return False, 'q/Q underflow'
            if depth:
                return False, 'unbalanced'
        return True, ''
    search = [
        ('dedupe_then_compress_keeps_content', lambda: expect(transform(source(issue_parts)), expected(issue_parts))),
        ('dedupe_then_compress_balanced_q', lambda: balanced(transform(source(issue_parts)))),
        ('control_compress_only', lambda: expect(transform(source(issue_parts), dedupe_first=False, compress=True), expected(issue_parts))),
    ]
    validation = [
        ('two_shared_parts_four_pages', lambda: expect(transform(source(shared_two, 4)), expected(shared_two, 4))),
        ('two_shared_parts_balanced', lambda: balanced(transform(source(shared_two, 4)))),
        ('identical_pages_all_keep_content', lambda: expect(transform(source(lambda i: [b'q\n', b'0 0 9 9 re f\n', b'Q\n'])),
                                                            expected(lambda i: [b'q\n', b'0 0 9 9 re f\n', b'Q\n']))),
        ('after_plain_rewrite', lambda: expect(transform(_rewrite(source(issue_parts), PdfReader, PdfWriter)), expected(issue_parts))),
        ('control_dedupe_only', lambda: expect(transform(source(issue_parts), compress=False), expected(issue_parts))),
        ('control_single_stream_pages', lambda: expect(transform(_single(PdfWriter, g)), [[b'0', b'0', b'5', b'5', b're', b'f']] * 2)),
    ]
    return search if phase == 'search' else validation


def _rewrite(data, PdfReader, PdfWriter):
    w = PdfWriter(clone_from=BytesIO(data))
    out = BytesIO()
    w.write(out)
    return out.getvalue()


def _single(PdfWriter, g):
    w = PdfWriter()
    for _ in range(2):
        page = w.add_blank_page(50, 50)
        s = g.DecodedStreamObject()
        s.set_data(b'0 0 5 5 re f')
        page[g.NameObject('/Contents')] = w._add_object(s)
    out = BytesIO()
    w.write(out)
    return out.getvalue()


CASES = {'N01': n01, 'N02': n02, 'N03': n03, 'N04': n04, 'N05': n05, 'N06': n06, 'N08': n08, 'N09': n09, 'N10': n10}


def upstream(tests):
    import pytest
    outcomes = {}

    class Collect:
        def pytest_runtest_logreport(self, report):
            if report.when == 'call' or report.outcome != 'passed':
                if report.nodeid not in outcomes or outcomes[report.nodeid] == 'passed':
                    outcomes[report.nodeid] = report.outcome
    import contextlib
    import io
    sink = io.StringIO()
    with contextlib.redirect_stdout(sink):
        code = pytest.main(['-q', '-p', 'no:cacheprovider', '-p', 'no:warnings', '-o', 'addopts=', '-m', 'not enable_socket'] + tests, plugins=[Collect()])
    return int(code), outcomes


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--case', required=True, choices=sorted(CASES))
    ap.add_argument('--phase', required=True, choices=('search', 'validation', 'upstream'))
    ap.add_argument('--code', required=True, help='candidate import root')
    ap.add_argument('--tools', required=True, nargs='+')
    ap.add_argument('--tests', nargs='*', default=[])
    args = ap.parse_args()
    sys.path[:0] = [args.code] + args.tools
    if args.phase == 'upstream':
        code, outcomes = upstream(args.tests)
        passed = sum(v == 'passed' for v in outcomes.values())
        print(json.dumps({'kind': 's10_upstream', 'case': args.case, 'pytest_exit': code, 'tests': len(outcomes),
                          'passed': passed, 'outcomes': outcomes}, sort_keys=True))
        return
    results = run_checks(CASES[args.case](args.phase))
    failed = sum(not r['ok'] for r in results)
    print(json.dumps({'kind': 's10_checks', 'case': args.case, 'phase': args.phase, 'checks': len(results),
                      'passed': len(results) - failed, 'failed': failed, 'results': results}, sort_keys=True))


if __name__ == '__main__':
    main()
