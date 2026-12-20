"""AD2 · D: наблюдения обхода и сводка владельцу из базы (nablyudeniya.py, svodka_iz_bazy.py; T-20261217-ai-director-2 D).
Подставной мир: срез из test_ad2_import, папка к5 с hod.txt и status.txt во временном «доме», окна рабочих подставлены.
Проверяем: шапка/к5/рабочие/«стоит N ч» берутся из базы; ✅ показанный скрыт; пропавшее окно — offline; непрочитанный источник —
цикл degraded; повтор того же слота не дублирует цикл; построчное сравнение ловит отличие и молчит на совпадении."""
import os
import sys
from datetime import datetime, timezone

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
sys.path.insert(0, os.path.dirname(__file__))
from test_ad2_import import srez  # noqa: E402  (remlab_tmp.use и путь к ad2 — там)
sys.path.insert(0, os.path.join(ROOT, 'tools', 'direktor', 'ad2'))
import import_tekushchee as imp  # noqa: E402
import nablyudeniya as nab  # noqa: E402
import store as s  # noqa: E402
import svodka_iz_bazy as sv  # noqa: E402

NOW = datetime(2026, 12, 17, 21, 44, tzinfo=timezone.utc)


def mir(tmp_path, pokazano='Z2\n'):
    vhod = srez(tmp_path / 'vhod')
    (vhod / 'zadachi-pokazano.txt').write_text(pokazano, encoding='utf-8')
    db = tmp_path / 'ad2.sqlite'
    imp.import_folder(db, vhod)
    k5 = tmp_path / 'dom' / 'remlab-logs' / 'T-20261216-k5-100'
    k5.mkdir(parents=True)
    (k5 / 'hod.txt').write_text('р6: ступень 10 идёт\n', encoding='utf-8')
    (k5 / 'status.txt').write_text('ступень 10 · сделано 7 · годно 5\n', encoding='utf-8')
    stary = NOW.timestamp() - 5 * 3600 - 60                    # ход 5 ч назад → «стоит 5 ч»
    os.utime(k5 / 'hod.txt', (stary, stary))
    return db, str(tmp_path / 'dom')


def test_svodka_iz_bazy(tmp_path):
    db, dom = mir(tmp_path)
    r = nab.sobrat(db, NOW, koren=dom, okna={'algor': ['рабочий 1'], 'pakardev': ['рабочий p1', 'рабочий p2']})
    assert r['state'] == 'degraded' and r['facts']['operations'].startswith('missing:') and r['novyj']
    with s.tx(db, True) as c:
        t = sv.sobrat(c, NOW, md=False)
    assert t[0] == 'Обход 21:44 чт · принято 0 из 2 по плану дня' and t[1].startswith('📋 открыто 2 · не видно: ')
    t = [t[0], *t[2:]]
    assert t[1] == '🎨 к5 · 100 товаров под этажи: ступень 10 · сделано 7 · годно 5'
    assert t[2] == '👷 Рабочих 3: algor 1 · pakardev 2 · 🖥 Salad ? машин · Clore ?'
    assert '⏳ 1. покрасить сотню — 5 % · ❗ стоит 5 ч' in t
    assert not any(x.startswith('✅ 2.') for x in t)          # показан раньше — скрыт
    assert '🕓 4. диапазон без журнала — 0 %' in t


def test_okna_offline_i_povtor_slota(tmp_path):
    db, dom = mir(tmp_path)
    nab.sobrat(db, NOW, koren=dom, okna={'algor': ['рабочий 1'], 'pakardev': ['рабочий p1', 'рабочий p2']})
    r = nab.sobrat(db, NOW.replace(minute=45), koren=dom, okna={'algor': None, 'pakardev': ['рабочий p1']})
    assert not r['novyj']                                       # тот же слот: факты уже зафиксированы, ничего не пишется
    with s.tx(db, True) as c:
        assert c.execute("SELECT count(*) FROM cycles").fetchone() == (1,)
        assert c.execute("SELECT status FROM workers WHERE id='pakardev/рабочий p2'").fetchone() == ('unknown',)
    r = nab.sobrat(db, NOW.replace(hour=22, minute=4), koren=dom, okna={'algor': None, 'pakardev': ['рабочий p1']})
    assert r['novyj'] and r['facts']['workers'].startswith('missing:')
    with s.tx(db, True) as c:
        assert c.execute("SELECT count(*) FROM cycles").fetchone() == (2,)
        assert c.execute("SELECT status FROM workers WHERE id='pakardev/рабочий p2'").fetchone() == ('offline',)
        assert c.execute("SELECT status FROM workers WHERE id='algor/рабочий 1'").fetchone() == ('unknown',)   # машина молчала — не трогаем
        t = sv.sobrat(c, NOW, md=False)
    assert t[3].startswith('👷 Рабочих 1+?: algor ? · pakardev 1')


def test_sravnenie(tmp_path):
    db, dom = mir(tmp_path)
    nab.sobrat(db, NOW, koren=dom, okna={'algor': [], 'pakardev': []})
    with s.tx(db, True) as c:
        t = sv.sobrat(c, NOW, md=True)
    assert sv.sravnit(t, list(t)) == []
    drugaya = list(t)
    drugaya[3] = drugaya[3] + 'x'
    assert len(sv.sravnit(t, drugaya)) == 1 and 'строка 4' in sv.sravnit(t, drugaya)[0]
    assert len(sv.sravnit(t, t[:-1])) == 1


def test_clore_iz_zakazov(tmp_path):
    db, dom = mir(tmp_path)
    r = nab.sobrat(db, NOW, koren=dom, okna={"algor": [], "pakardev": []}, clore=(2, ["11", "12"]))
    assert "Clore заказов 2 [11,12]" in r["facts"]["operations"] and r["state"] == "degraded"   # Salad по-прежнему не читается
    with s.tx(db, True) as c:
        assert sv.sobrat(c, NOW, md=False)[3].endswith("Clore 2")
    db2, dom2 = mir(tmp_path / "b") if (tmp_path / "b").mkdir() is None else None
    r2 = nab.sobrat(db2, NOW, koren=dom2, okna={"algor": [], "pakardev": []})
    assert "Clore не прочитан" in r2["facts"]["operations"]                                  # AD2_BEZ_SETI: сети нет — «?», не 0
    with s.tx(db2, True) as c:
        assert sv.sobrat(c, NOW, md=False)[3].endswith("Clore ?")


def test_k5_istochnik_iz_reestra_i_vozrast(tmp_path):
    """18.12 13:38: в /plan была вчерашняя строка к5 (зашитая папка, старый status.txt). Папка к5 — из реестра, старше 3 ч — «хода нет с …»."""
    rows = [("Z5", ["Z5", "x", "другое", "10", "p1", "1", "~/remlab-logs/T-20261218-drugoe/brif.md"], 1),
            ("Z32", ["Z32", "x", "100 товаров покрасить к5 к утру", "5", "p6", "2", "~/remlab-logs/T-20261220-k5-novaya/brif.md"], 1)]
    assert nab.k5_papka(rows) == "~/remlab-logs/T-20261220-k5-novaya"
    assert nab.k5_papka(rows[:1]) == nab.K5_PAPKA
    db, dom = mir(tmp_path)
    k5 = tmp_path / "dom" / "remlab-logs" / "T-20261216-k5-100"
    for f in ("status.txt", "hod.txt"):
        os.utime(k5 / f, (NOW.timestamp() - 21 * 3600,) * 2)
    nab.sobrat(db, NOW, koren=dom, okna={"algor": [], "pakardev": []}, clore=False)
    with s.tx(db, True) as c:
        t = sv.sobrat(c, NOW, md=False)
    assert t[2].startswith("🎨 к5 · 100 товаров под этажи: хода нет с ") and t[2].endswith("(21 ч)")
