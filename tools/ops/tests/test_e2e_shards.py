"""Деление e2e по времени (Z85, tools/ops/e2e_shards.py): ни один файл не теряется и не дублируется, части не пусты, число частей = как в ci.yml.
  python tools/ops/tests/test_e2e_shards.py   (CI, job ops; pytest тоже подберёт)"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))
import e2e_shards as S  # noqa: E402


def test_kazhdyj_fajl_v_odnoj_chasti():
    w = S.load()
    files = S.spec_files()
    assert files, 'нет e2e/*.spec.ts'
    got = []
    for n in range(1, w['parts'] + 1):
        part = [f for f, i in S.assign(files, w['parts'], w).items() if i == n]
        assert part, 'пустая часть %d' % n
        got += part
    assert sorted(got) == sorted(files), 'файлы потеряны или продублированы'


def test_spec_v_podpapke_tozhe_v_chasti():
    """Z3826: e2e/lk/m4/kategorii.spec.ts лежал в подпапке, а деление брало только e2e/*.spec.ts — спека не шла ни в одной части CI. Каждая *.spec.ts под e2e/ — в делении."""
    na_diske = []
    for root, _dirs, names in os.walk(os.path.join(S.REPO, 'e2e')):
        na_diske += [os.path.relpath(os.path.join(root, n), S.REPO).replace(os.sep, '/') for n in names if n.endswith('.spec.ts')]
    assert sorted(na_diske) == S.spec_files(), 'деление не видит часть спек (подпапки?)'
    w = S.load()
    plan = S.assign(S.spec_files(), w['parts'], w)
    assert all(1 <= plan[f] <= w['parts'] for f in na_diske if f.count('/') > 1), 'спека из подпапки не попала в часть'


def test_chislo_chastej_kak_v_ci():
    import yaml
    with open(os.path.join(S.REPO, '.github', 'workflows', 'ci.yml'), encoding='utf-8') as f:
        parts = yaml.safe_load(f)['jobs']['e2e']['strategy']['matrix']['part']
    assert S.load()['parts'] == len(parts) - 1, 'e2e-shards.json: parts = число частей Playwright в ci.yml (без последней — лист и кадры)'


def test_novyj_fajl_bez_vesa_ne_teryaetsya():
    w = S.load()
    files = S.spec_files() + ['e2e/novyj-bez-vesa.spec.ts']
    plan = S.assign(files, w['parts'], w)
    assert set(plan) == set(files) and 1 <= plan['e2e/novyj-bez-vesa.spec.ts'] <= w['parts']


def test_derzhit_balans():
    w = S.load()
    files = S.spec_files()
    t = [0.0] * w['parts']
    for f, i in S.assign(files, w['parts'], w).items():
        t[i - 1] += w['files'].get(f, w['default_s'])
    flat = w['files'].get('e2e/flat3d.spec.ts', 0)
    assert max(t) <= max(flat, sum(t) / w['parts']) * 1.3, 'части неровные: %r' % t


if __name__ == '__main__':
    for k, v in sorted(globals().items()):
        if k.startswith('test_') and callable(v):
            v()
            print('OK  ', k)
