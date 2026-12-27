"""Z167-n8: режим «цвет не менять» (`cvet_ne_menyat`, ветка VecShape/1.1) — шаг цвета меряет, но файл остаётся байт в байт; без ключа — как раньше.
Проверка 1 — выключатель `_rezhim_tolko_merka` (ключ без проекции включает режим; без ключа и без настоящей проекции — нет). Проверка 2 — сквозная: `vypolnit` с режимом копирует вход БАЙТ В БАЙТ,
контроль — без режима тот же вход сдвигается. Мутанты: режим не копирует вход (цвет правится) — красная; выключатель игнорирует ключ — красная.
  python3 tools/scout/konveyer/tests/test_cvet_ne_menyat.py      (нужны numpy, cv2, scipy — гонять на cpu1/в CI)"""
from __future__ import annotations

import os
import sys
import types

HERE = os.path.dirname(os.path.abspath(__file__))
KON = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, KON)
sys.path.insert(0, os.path.dirname(KON))
sys.path.insert(0, os.path.abspath(os.path.join(KON, '..', '..', '..')))
import shag_cvet as S0  # noqa: E402

PUT = os.path.join(KON, 'shag_cvet.py')


class _T:
    def __init__(self, fayly=None):
        self.fayly = fayly or {}


def proverka_vyklyuchatel(S):
    assert S._rezhim_tolko_merka(_T(), {'cvet_ne_menyat': True}) is True, 'ключ включает режим и без проекции'
    assert S._rezhim_tolko_merka(_T(), {}) is False, 'без ключа и без проекции — прежнее поведение'
    assert S._rezhim_tolko_merka(_T(), {'cvet_tolko_merka_posle_proekcii': True}) is False, 'ключ проекции без настоящего файла — не режим'


def proverka_fajl_bajt_v_bajt(S):
    try:
        import cv2  # noqa: F401
        import test_shag_cvet as T
    except Exception:  # noqa: BLE001 — нет cv2/геометрии: сквозная проверка не запускается (в CI они есть)
        return
    import remlab_tmp
    with remlab_tmp.tmpdir('cvet-ne-menyat-') as d:
        istina = os.path.join(d, 'true.glb')
        T._dve_chasti(istina, (170, 170, 170), (95, 95, 95), d)
        foto = T._foto_iz(istina, d)
        glb = os.path.join(d, 'forma.glb')
        ch = T._dve_chasti(glb, (125, 125, 125), (125, 125, 125), d)
        out_a = os.path.join(d, 'cvet-a.glb')
        S.vypolnit(glb, foto, out_a, chasti=ch, pcc=False, tur=T._tur(), P={'tolko_merka': True})
        assert open(out_a, 'rb').read() == open(glb, 'rb').read(), 'в режиме «цвет не менять» файл не должен отличаться ни на байт'
        out_b = os.path.join(d, 'cvet-b.glb')
        S.vypolnit(glb, foto, out_b, chasti=ch, pcc=False, tur=T._tur())
        assert open(out_b, 'rb').read() != open(glb, 'rb').read(), 'контроль: без режима шаг сдвигает цвет (иначе проверка ничего не ловит)'


PROVERKI = [proverka_vyklyuchatel, proverka_fajl_bajt_v_bajt]

MUTANTY = [
    ("        if P.get('tolko_merka'):\n            import shutil\n", "        if False:\n            import shutil\n"),
    ("    return bool(dop.get('cvet_ne_menyat')) or _proekciya_zapisana(tovar, dop)", "    return _proekciya_zapisana(tovar, dop)"),
]


def zagruzit_mutant(star, nov):
    src = open(PUT, encoding='utf-8').read()
    assert src.count(star) == 1, ('мутант не нашёл место ровно один раз', star, src.count(star))
    mod = types.ModuleType('shag_cvet_mutant')
    mod.__file__ = PUT
    exec(compile(src.replace(star, nov), PUT, 'exec'), mod.__dict__)
    return mod


def prognat(M):
    padeniya = []
    for ch in PROVERKI:
        try:
            ch(M)
        except Exception as e:                                                      # noqa: BLE001
            padeniya.append((ch.__name__, repr(e)[:200]))
    return padeniya


def test_proverki():
    p = prognat(S0)
    assert not p, p


def test_mutanty():
    zhivye = [star for star, nov in MUTANTY if not prognat(zagruzit_mutant(star, nov))]
    assert not zhivye, ('мутанты остались зелёными', zhivye)


if __name__ == '__main__':
    p = prognat(S0)
    for n, e in p:
        print('КРАСНЫЙ', n, e)
    zh = []
    for star, nov in MUTANTY:
        if not prognat(zagruzit_mutant(star, nov)):
            zh.append(star)
            print('МУТАНТ ЗЕЛЁНЫЙ:', star)
    print(f'проверок {len(PROVERKI)} · красных {len(p)} · мутантов {len(MUTANTY)} · зелёных мутантов {len(zh)}')
    sys.exit(1 if (p or zh) else 0)
