"""AD2 · короткая сводка владельцу (svodka_iz_bazy.kratkaya; директор 18.12 07:05): 5–8 строк одним сообщением, % у каждой строки
только из реестра, ✅ только 100 %, сначала изменившееся за обход (✅, ⏳ «было → стало», 🆕), затем ❗ застрявшие, ❓ в конце,
лишнее — «ещё N — в /plan», меньше пяти — добор открытыми; полное — в /plan (dostavka: fayl_plan)."""
import os
import sys
from datetime import datetime, timezone

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
sys.path.insert(0, os.path.dirname(__file__))
from test_ad2_dostavka import OKNA, aktivnaya, at  # noqa: E402  (remlab_tmp.use, AD2_BEZ_SETI, путь к ad2)
sys.path.insert(0, os.path.join(ROOT, 'tools', 'direktor', 'ad2'))
import dostavka as dv  # noqa: E402
import svodka_iz_bazy as sv  # noqa: E402

NOW = datetime(2026, 12, 18, 6, 38, tzinfo=timezone.utc)
ZZ = [dict(id=f'Z{n}', sut=f'задача {n} ' + 'длинное описание ' * (6 if n == 74 else 0), pr=p, kto='p1') for n, p in
      ((32, 5), (44, 99), (50, 95), (53, 100), (54, 95), (74, 60), (76, 85), (77, 95), (78, 0))]
PREZHDE = {'Z32': 5, 'Z44': 99, 'Z50': 95, 'Z53': 90, 'Z54': 95, 'Z74': 90, 'Z76': 85, 'Z77': 95}
STOIT = {'Z50': 15.2, 'Z32': 14.1, 'Z54': 14.0, 'Z44': 13.9, 'Z77': 4.2}


def test_poryadok_i_predel():
    t = sv.kratkaya(ZZ, PREZHDE, STOIT, NOW, ['❓ 118, 121 — у владельца'])
    assert 5 <= len(t) <= 8 and t[0].startswith('*Обход 06:38') and t[-1] == '❓ 118, 121 — у владельца'
    assert t[1].startswith('✅ 53.') and t[1].endswith('— 100 %')
    assert t[2].startswith('⏳ 74.') and t[2].endswith('90 → 60 %') and '…' in t[2]             # длинная суть сокращена
    assert t[3].startswith('🆕 78.') and t[4].startswith('❗ 50.') and 'стоит 15 ч' in t[4]
    assert t[-2].startswith('… ещё ') and t[-2].endswith('— в /plan')
    assert all(' %' in x for x in t[1:-2])                                                       # % у каждой строки задачи
    assert not any(x.startswith('✅') and '100 %' not in x for x in t)


def test_bez_izmenenij_i_dobor():
    t = sv.kratkaya(ZZ[:2], {'Z32': 5, 'Z44': 99}, {}, NOW)
    assert t[1] == 'за обход без изменений' and len(t) >= 4                                       # строк задач мало — добор
    assert any(x.startswith('⏳ 32.') and x.endswith('— 5 %') for x in t)
    assert sv.kratkaya(ZZ, None, {}, NOW)[0].startswith('*Обход')                                 # первый обход: прошлого нет


def test_dostavka_korotko_i_plan_polno(tmp_path):
    akt, dom = aktivnaya(tmp_path)
    r = dv.vydat(akt, 'dir-A', at('09:02'), tmp_path / 'vyp', okna=OKNA, koren=dom, voprosy=['❓ 118 — у владельца'])
    korot = open(r['fayl'], encoding='utf-8').read().splitlines()
    poln = open(r['fayl_plan'], encoding='utf-8').read().splitlines()
    assert len(korot) <= 8 and korot[-1] == '❓ 118 — у владельца' and len(poln) > len(korot)   # открытых 2 — пяти строк не набрать
    dv.kvitanciya(akt, r['vypusk'], '9001')
    assert dv.plan(akt)[1].splitlines() == korot                                                  # выпуск (квитанция) — короткий текст


def test_zhdut_odnoj_strokoj():
    """18.12 14:07: ждущие внешнего — не ❗, а одна строка «⏸ ждут выкладки/владельца: N (номера)»; ❗ — только настоящие."""
    zz = [dict(id="Z32", sut="покраска к5", pr=5, kto="p6"), dict(id="Z50", sut="контур", pr=98, kto="в main, ждёт выкладки n34"),
          dict(id="Z44", sut="сборка", pr=99, kto="ждёт первой правки владельца"), dict(id="Z78", sut="агент", pr=95, kto="p3 готово, в пачке, выкладка")]
    t = sv.kratkaya(zz, {z["id"]: z["pr"] for z in zz}, {"Z50": 22, "Z32": 21, "Z44": 21, "Z78": 6}, NOW)
    assert [x for x in t if x.startswith("❗")] == ["❗ 32. покраска к5 — 5 % · стоит 21 ч"]
    assert "⏸ ждут выкладки/владельца: 3 (50, 44, 78)" in t
