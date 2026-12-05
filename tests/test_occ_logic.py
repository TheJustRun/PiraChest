import datetime as d
import importlib.util
import os
import sys

root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
path = os.path.join(root, 'src', 'gui', 'stuff', 'occ', '__init__.py')
src = open(path, encoding='utf-8').read().replace('from .overlay import OccasionOverlay', '')
ns = {'__file__': path}
exec(compile(src, path, 'exec'), ns)
ids, cur = ns['active_ids'], ns['current']


class S:
    occasions_enabled = True


cases = [
    ((2026, 9, 16), 'birthday'), ((2026, 7, 22), 'anniversary'), ((2025, 7, 22), None),
    ((2026, 12, 31), 'newyear'), ((2027, 1, 1), 'newyear'), ((2026, 12, 24), 'christmas'),
    ((2027, 2, 20), 'ramadan'), ((2026, 5, 5), None),
]
bad = 0
for ymd, want in cases:
    got = ids(d.date(*ymd))
    ok = (want in got) if want else not got
    bad += not ok
    print('OK ' if ok else 'FAIL', ymd, got, 'expected', want)
S.occasions_enabled = False
assert cur(S, d.date(2026, 9, 16)) is None
for e in ('en', 'de', 'es', 'ru', 'ar'):
    import json
    st = json.load(open(os.path.join(root, 'src', 'gui', 'lang', f'{e}.json'), encoding='utf-8'))['strings']
    for o in ('birthday', 'anniversary', 'newyear', 'christmas', 'ramadan'):
        for k in (f'occ.{o}.splash', 'settings.occ_card_title', 'settings.occ_card_content', 'settings.group_occasions'):
            if k not in st:
                bad += 1
                print('MISSING', e, k)
print('FAILED' if bad else 'ALL PASSED')
sys.exit(1 if bad else 0)
