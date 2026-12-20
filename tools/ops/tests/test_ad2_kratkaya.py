"""AD2 · короткая сводка владельцу (svodka_iz_bazy.kratkaya; директор 18.12 07:05): 5–8 строк одним сообщением, % у каждой строки
только из реестра, ✅ только 100 %, сначала изменившееся за обход (✅, ⏳ «было → стало», 🆕), затем ❗ застрявшие, ❓ в конце,
лишнее — «ещё N — в /plan», меньше пяти — добор открытыми; полное — в /plan (dostavka: fayl_plan)."""
import json
import os
import sys
from datetime import datetime, timezone

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
sys.path.insert(0, os.path.dirname(__file__))
from test_ad2_dostavka import OKNA, aktivnaya, at, kvit  # noqa: E402  (remlab_tmp.use, AD2_BEZ_SETI, путь к ad2)
sys.path.insert(0, os.path.join(ROOT, 'tools', 'direktor', 'ad2'))
import dostavka as dv  # noqa: E402
import scenarii2 as sc  # noqa: E402
import store as s  # noqa: E402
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


def test_ni_odno_zavershenie_ne_teryaetsya():
    """Аудит 16 п. 6: переполнение восьми строк не глотает ✅; названо — то и считается сообщённым; переоткрытая и снова готовая — снова ✅."""
    zz = [dict(id=f'Z{n}', sut=f'дело {n}', pr=100, kto='') for n in range(30, 45)] + ZZ[5:7]
    t = sv.kratkaya(zz, {z['id']: z['pr'] for z in zz} | {'Z33': 90}, STOIT, NOW, ['❓ 1'], soobshch={'Z30', 'Z33'})
    assert len(t) <= 8 and t[1].startswith('✅ 33.') and t[4].startswith('✅ ещё готовы: ')
    assert sv.gotovye_v_tekste('\n'.join(t)) == {f'Z{n}' for n in range(31, 45)}
    t = sv.kratkaya(zz, None, {}, NOW, [f'❓ {n}' for n in range(5)], dop=['❗ AD2: сбой'], soobshch={'Z30'})   # место на одну строку
    assert len(t) <= 8 and sv.gotovye_v_tekste('\n'.join(t)) in ({f'Z{n}' for n in range(31, 45)}, set())
    assert sv.gotovye_v_tekste('✅ 53\\. дело 7 — 100 %\n⏳ 8\\. ✅ 9 %') == {'Z53'}


def test_zavershenie_do_dostavki(tmp_path):
    """Z2 готова, владельцу не названа → ✅ в выпуске; выпуск не дошёл — ✅ снова в следующем; дошёл — больше нет."""
    akt, dom = aktivnaya(tmp_path, pokazano='')

    def vyd(hhmm):
        r = dv.vydat(akt, 'dir-A', at(hhmm), tmp_path / 'vyp', okna=OKNA, koren=dom)
        return r['vypusk'], sv.gotovye_v_tekste(open(r['fayl'], encoding='utf-8').read())
    r, g = vyd('09:02')
    assert g == {'Z2'}
    with s.tx(akt) as c:
        dv.d.lost(c, r)
    dv.ne_doshlo(akt, r, 'проверка')
    r, g = vyd('09:17')
    assert g == {'Z2'}
    kvit(akt, r, '9003')
    assert vyd('09:32')[1] == set()


def test_sostav_snimok_i_kanal_plana(tmp_path):
    akt, dom = aktivnaya(tmp_path)
    with s.tx(akt) as c:
        t = s.token(c)
        sc.prinyat_zadachu(c, t, 'Z1')                                                            # принята, но в реестре не 100 % — в тексте её нет
    r = dv.vydat(akt, 'dir-A', at('09:02'), tmp_path / 'vyp', okna=OKNA, koren=dom)
    with s.tx(akt, True) as c:
        assert c.execute('SELECT count(*) FROM report_items').fetchone()[0] == 0                  # как Z53 18.12: не названа — не сообщена
        sn = json.loads(c.execute('SELECT snapshot FROM reports').fetchone()[0])[2]
    plan = open(r['fayl_plan'], encoding='utf-8').read()
    assert sn['snimok'] in plan and sn['plan_sha'] == s.sha(plan)
    kuda = tmp_path / 'svodka-obhoda.md'
    assert dv.plan_zapisan(akt, r['vypusk'], r['fayl_plan'], kuda)['snimok'] == sn['snimok'] and kuda.read_text(encoding='utf-8') == plan
    with s.tx(akt, True) as c:
        assert c.execute('SELECT state FROM deliveries').fetchone() == ('inflight',)              # /plan записан — сводка всё равно не доставлена
    with pytest.raises(s.Conflict, match='не от этого'):
        dv.plan_zapisan(akt, r['vypusk'], r['fayl'], kuda)


def test_shapka_po_planu_dnya(tmp_path):
    """Аудит 16 п. 7: план дня — открытые в первом цикле дня; 100 % в реестре без приёмки — не «принято»; новые не меняют знаменатель."""
    akt, dom = aktivnaya(tmp_path)

    def vid(hhmm, **kw):
        with s.tx(akt, True) as c:
            zz = [dict(id=z, sut=f[2], pr=int(f[3]), kto=f[4]) for z, f, _ in sv.zadachi(c)[1]]
            zz = [dict(z, pr=kw.get(z['id'], z['pr'])) for z in zz] + [dict(id=k, sut='', pr=p, kto='') for k, p in kw.items() if k == 'Z99']
            return sv.plan_dnya(c, at(hhmm), zz)
    r = dv.vydat(akt, 'dir-A', at('07:17'), tmp_path / 'vyp', okna=OKNA, koren=dom)
    t = open(r['fayl'], encoding='utf-8').read().replace('\\', '')
    assert '%*' not in t and 'принято 0 из 2 по плану дня*' in t and '📋 открыто 2 · не видно: Salad, Clore' in t
    p = vid('09:02', Z1=100, Z99=10)
    assert (p['prinyato'], p['bez_proverki'], p['vsego'], p['dobavleno'], p['otkryto']) == (0, 1, 2, 1, 2)
    with s.tx(akt) as c:
        sc.prinyat_zadachu(c, s.token(c), 'Z1')
    p = vid('09:02', Z1=100)
    assert (p['prinyato'], p['bez_proverki'], p['vsego']) == (1, 0, 2)
    assert sv.shapka(p, at('09:02'))[0].endswith('принято 1 из 2 по плану дня')
    pusto = sv.shapka(dict(p, zadach=0, vsego=0), at('09:02'))
    assert 'реестр задач пуст' in pusto[0] and pusto[1].startswith('❗') and '100' not in ''.join(pusto)


def test_tihie_chasy_s_20(tmp_path):
    akt, dom = aktivnaya(tmp_path)
    r = dv.vydat(akt, 'dir-A', at('20:02'), tmp_path / 'vyp', okna=OKNA, koren=dom)               # 18.12 сводки шли до 20:47
    assert r['vypusk'] is None and 'с 20:00' in r['pochemu']
    with s.tx(akt, True) as c:
        assert c.execute('SELECT count(*) FROM cycles').fetchone()[0] == 1                        # сам обход записан


def test_dostavka_korotko_i_plan_polno(tmp_path):
    akt, dom = aktivnaya(tmp_path)
    r = dv.vydat(akt, 'dir-A', at('09:02'), tmp_path / 'vyp', okna=OKNA, koren=dom, voprosy=['❓ 118 — у владельца'])
    korot = open(r['fayl'], encoding='utf-8').read().splitlines()
    poln = open(r['fayl_plan'], encoding='utf-8').read().splitlines()
    assert len(korot) <= 8 and korot[-1] == '❓ 118 — у владельца' and len(poln) > len(korot)   # открытых 2 — пяти строк не набрать
    kvit(akt, r['vypusk'], '9001')
    assert dv.plan(akt)[1].splitlines() == korot                                                  # выпуск (квитанция) — короткий текст


def test_zhdut_odnoj_strokoj():
    """18.12 14:07: ждущие внешнего — не ❗, а одна строка «⏸ ждут выкладки/владельца: N (номера)»; ❗ — только настоящие."""
    zz = [dict(id="Z32", sut="покраска к5", pr=5, kto="p6"), dict(id="Z50", sut="контур", pr=98, kto="в main, ждёт выкладки n34"),
          dict(id="Z44", sut="сборка", pr=99, kto="ждёт первой правки владельца"), dict(id="Z78", sut="агент", pr=95, kto="p3 готово, в пачке, выкладка")]
    t = sv.kratkaya(zz, {z["id"]: z["pr"] for z in zz}, {"Z50": 22, "Z32": 21, "Z44": 21, "Z78": 6}, NOW)
    assert [x for x in t if x.startswith("❗")] == ["❗ 32. покраска к5 — 5 % · стоит 21 ч"]
    assert "⏸ ждут выкладки/владельца: 3 (50, 44, 78)" in t
