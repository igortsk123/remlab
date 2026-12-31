"""Z2887 (p15; слово директора 20:13/20:28, plan-prostoj.md шаг 10): fajly_zadachi брала всю фразу после «Файлы:» — «пересечение файлов» ложно срабатывало между всеми
КОД-задачами №3 Z2850–Z2873, и чужому окну их не отдавали (круг 20:10: готовых 40, назначено 1). Теперь — только слова-пути (с «/» или с расширением), фраза обрывается на конце
предложения; «~/…», «/…», «://», «<…>» путями не считаются. Фикстура — дословные тексты Z2850 и Z2851 из очереди (z2887_zadachi.json).

  bash ~/remlab-logs/na-azure pytest tools/ops/tests/test_fajly_zadachi_z2887.py -q"""
import json
import os
import re
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'direktor'))
import raspredelenie_okon as R  # noqa: E402

pytest.importorskip('yaml')

FIX = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'z2887_zadachi.json'), encoding='utf-8'))
KONF = R.proverit_konfig({'vneshnee_s_fajlami': [3]})      # №3: чужому окну — только с отметкой «файлы: …» и без пересечения (s23)
RES = R.razobrat_limity('m1       10 %, сброс 6 января · данные 30 среда, 11:13 | рабочих окон 5, в ходе 0 | ОЗУ своб 3 ГБ\n')


def staraya_fajly_zadachi(r):
    """Прежняя реализация (до Z2887) — для доказательства, что фикстура воспроизводит ошибку."""
    m = R.FAJLY.search(str(r.get('tekst') or ''))
    return {p.strip().lstrip('./') for p in re.split(r'[,;\s]+', m.group(1)) if p.strip()} if m else set()


def Z(z, n, tekst, sost='gotova', kto=None, id_=1):
    return dict(z=z, napr=n, prioritet=1, sost=sost, ispolnitel=kto, id=id_, sozd_t=id_, tekst=tekst)


def okno(i, n):
    return dict(mashina='m1', okno=f'work:remlab-a{i}', vid='prostoj', minuty=30, napravlenie=n)


def f(tekst):
    return R.fajly_zadachi(dict(tekst=tekst))


# ── 1) настоящие задачи из очереди ───────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_fiksutra_vosproizvodit_oshibku_staraya_realizaciya_ih_peresekaet():
    a, b = (dict(tekst=FIX[z]) for z in ('Z2850', 'Z2851'))
    assert len(staraya_fajly_zadachi(a)) > 20      # было: ~90 слов прозы в «файлах»
    assert R.peresechenie_faylov(staraya_fajly_zadachi(a), staraya_fajly_zadachi(b))      # и общее слово («в», «~/remlab-logs/na-azure»…) → ложное пересечение


def test_z2850_i_z2851_fajly_tolko_put_i_ne_peresekayutsya():
    a, b = (R.fajly_zadachi(dict(tekst=FIX[z])) for z in ('Z2850', 'Z2851'))
    assert a == {'tests/unit/lk-menu-access-matrix.test.ts'}
    assert b == {'tests/unit/admin-page-access.test.ts'}
    assert not R.peresechenie_faylov(a, b)


# ── 2) формат фразы ──────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_sohraneno_spisok_katalog_i_otmetka_bez_faylov():
    assert f('шаг · файлы: a/b.py, c/ · внешнее исполнение: да') == {'a/b.py', 'c/'}
    assert f('Файлы: maket-vse/figma-zalivka/. Приёмка: в «Фигме» всё есть') == {'maket-vse/figma-zalivka/'}
    assert f('без отметки, хотя слова tools/a.py есть') == set()      # без «файлы:» — пусто (как было)
    assert f('файлы: ничего нового нет') == set()      # слова без «/» и без расширения отбрасываются


def test_plyus_ryadom_so_slovami_skobki_tochka_zapyataya_snimayutsya():
    assert f('файлы: +tests/unit/x.test.ts.') == {'tests/unit/x.test.ts'}
    assert f('файлы: (tools/a.py), -lib/b.ts; ./c/d.md,') == {'tools/a.py', 'lib/b.ts', 'c/d.md'}
    assert f('файлы: README.md и docs/x.yaml') == {'README.md', 'docs/x.yaml'}      # слово «и» отброшено, пути обоих рядом остались
    assert f('файлы: A.TS b.Py') == {'A.TS', 'b.Py'}      # расширение — без учёта регистра


def test_ne_puti_repozitoriya_otbrasyvayutsya():
    assert f('файлы: ~/remlab-logs/na-azure /home/x/y.py https://a.b/c.html <команда> tools/ok.py') == {'tools/ok.py'}
    assert f('файлы: .github/workflows/ci.yml') == {'github/workflows/ci.yml'}      # «./» слева снимается, как и раньше


def test_pustoe_i_none_ne_padayut():
    assert R.fajly_zadachi(dict(tekst=None)) == set() and R.fajly_zadachi({}) == set() and f('файлы: ') == set() and f('файлы: .') == set()


# ── 3) пересечение по-настоящему работает ────────────────────────────────────────────────────────────────────────────────────────────────────

def test_dve_zadachi_s_odnim_realnym_faylom_peresekayutsya_katalog_i_fayl_vnutri_tozhe():
    a = f('КОД · первая. Файлы: +tests/unit/x.test.ts. Приёмка: всё · бриф: b.md')
    b = f('КОД · вторая. Файлы: tests/unit/x.test.ts, lib/y.ts. Приёмка: другое · бриф: b.md')
    assert R.peresechenie_faylov(a, b)
    assert R.peresechenie_faylov(f('файлы: lib/'), f('файлы: lib/a/b.ts')) and R.peresechenie_faylov(f('файлы: lib/a/b.ts'), f('файлы: lib/'))
    assert not R.peresechenie_faylov(f('файлы: lib/a.ts'), f('файлы: lib/b.ts'))


def test_peresechenie_s_vzyatoy_zadachey_po_realnomu_faylu_po_prezhnemu_otkaz():
    tail = ' Приёмка: тест. Проверки (bash ~/remlab-logs/na-azure <команда>; тяжёлого нельзя). Правила: не пушить (общий .git/config не менять).'
    zs = [Z('Z2-v', 3, 'КОД · взятая. Файлы: lib/x.ts.' + tail, sost='vzyata', kto='a9', id_=1),
          Z('Z2-a', 3, 'КОД · та же область. Файлы: lib/x.ts.' + tail, id_=2),
          Z('Z2-b', 3, 'КОД · другая область. Файлы: lib/y.ts.' + tail, id_=3)]
    r = R.raspredelit(zs, [okno(1, '7')], {}, RES, KONF)
    assert [a['z'] for a in r['naznacheniya']] == ['Z2-b']
    assert ('Z2-a', 'пересечение файлов с задачей в работе — чужому окну не отдаю') in r['otkazy']


# ── 4) 24 задачи №3 при 5 свободных окнах чужих направлений ──────────────────────────────────────────────────────────────────────────────────

def zadachi_n3():
    """Z2850–Z2873: тот же шаблон, что у настоящих (фикстура), у каждой свой файл теста."""
    obrazec = FIX['Z2850']
    return [Z(f'Z{2850 + i}', 3, obrazec.replace('lk-menu-access-matrix', f'lk-zadacha-{i:02d}'), id_=100 + i) for i in range(24)]


def test_24_zadachi_n3_pri_5_chuzhih_oknah_naznachayutsya_5_za_krug():
    zs = zadachi_n3()
    assert len({tuple(sorted(R.fajly_zadachi(z))) for z in zs}) == 24 and all(len(R.fajly_zadachi(z)) == 1 for z in zs)
    okna = [okno(i, n) for i, n in zip(range(1, 6), ('1', '4', '5', '6', '7'))]
    r = R.raspredelit(zs, okna, {}, RES, KONF)
    assert len(r['naznacheniya']) >= 4 and len({a['okno'] for a in r['naznacheniya']}) == len(r['naznacheniya'])
    assert all(a['napr'] == '3' and a['zaim'] for a in r['naznacheniya'])
    assert not [o for o in r['otkazy'] if 'пересечение' in o[1]]


def test_24_zadachi_n3_so_staroy_realizaciey_vydayutsya_ne_bolshe_odnoy(monkeypatch):
    monkeypatch.setattr(R, 'fajly_zadachi', staraya_fajly_zadachi)
    okna = [okno(i, n) for i, n in zip(range(1, 6), ('1', '4', '5', '6', '7'))]
    r = R.raspredelit(zadachi_n3(), okna, {}, RES, KONF)
    assert len(r['naznacheniya']) <= 1 and [o for o in r['otkazy'] if 'пересечение' in o[1]]      # воспроизводит «готовых 40, назначено 1»
