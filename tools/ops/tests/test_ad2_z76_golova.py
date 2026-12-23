"""Z76 (23.12, директор + владелец TG 4722): ложная тревога «поручение раньше прочитанной записи — задача не видна».
Первое чтение длинной записи (>16 МБ) берёт хвост, а бриф с номером задачи лежит в НАЧАЛЕ файла — задача терялась навсегда (common рабочий 2/6/7, router r3/r4).
Теперь начало дочитывается ради одних поручений (rabochie_uzel.golova), старый propusk в базе снимается."""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
from test_ad2_dostavka import aktivnaya  # noqa: E402,F401  (пути к ad2)
import rabochie as R  # noqa: E402
import rabochie_uzel as U  # noqa: E402


def strok(**e):
    return json.dumps(e, ensure_ascii=False, separators=(',', ':'))


def zapis_s_brifom(tmp_path, hvost=2000):
    """Бриф с номером в начале, затем много служебных строк и вывод инструмента — длиннее хвоста."""
    f = tmp_path / 's.jsonl'
    nach = [strok(type='user', timestamp='2026-12-20T10:00:00Z', message=dict(content='[рабочий 2 common] Z99 · разбор')),
            strok(type='assistant', timestamp='2026-12-20T10:01:00Z', message=dict(content=[dict(type='text', text='взял')]))]
    seredina = [strok(type='user', timestamp='2026-12-20T11:00:00Z', message=dict(content=[dict(type='tool_result', content='[рабочий 9 router] Z1 · это вывод, не поручение ' + 'x' * 300)]))] * 20
    konec = [strok(type='user', timestamp='2026-12-23T06:00:00Z', message=dict(content='[директор] дальше без номера'))]
    f.write_text('\n'.join(nach + seredina + konec) + '\n', encoding='utf-8')
    return f


def test_golova_nahodit_brif_v_nachale(tmp_path, monkeypatch):
    f = zapis_s_brifom(tmp_path)
    monkeypatch.setattr(U, 'HVOST_B', 1500)                                  # хвост короче файла — как у записи >16 МБ
    stroki, nov, propusk = U.chitat(str(f), None)
    assert propusk and [x for _, x in stroki][-1].startswith('{"type":"user"')
    por, polno = U.golova(str(f), stroki[0][0])
    assert polno and por == [['2026-12-20T10:00:00Z', 'brif', 'Z99', []]]     # вывод инструмента с шапкой — не поручение


def test_zapis_dochityvaet_nachalo_i_snimaet_propusk(tmp_path, monkeypatch):
    f = zapis_s_brifom(tmp_path)
    monkeypatch.setattr(U, 'HVOST_B', 1500)
    monkeypatch.setenv('HOME', str(tmp_path / 'dom'))
    proj = tmp_path / 'dom' / '.claude' / 'projects' / '-home-x-remlab'
    proj.mkdir(parents=True)
    os.replace(f, proj / 'sid1.jsonl')
    z = U.zapis('/home/x/remlab', 'sid1', None)
    assert not z['propusk'] and z['golova']
    assert z['poruch'][0] == ['2026-12-20T10:00:00Z', 'brif', 'Z99', []] and z['poruch'][-1][1:3] == ['slovo', None]
    # со своей позиции, но старый propusk в базе: узел просят дочитать начало (golova_nado) — поручение возвращается, события — нет
    z2 = U.zapis('/home/x/remlab', 'sid1', z['poz'], golova_nado=True)
    assert z2['golova'] and z2['sob'] == [] and [x[1:3] for x in z2['poruch']] == [['brif', 'Z99'], ['slovo', None]]   # всё до позиции
    z3 = U.zapis('/home/x/remlab', 'sid1', z['poz'])                          # не просили и не пропущено — начало не читаем
    assert not z3['golova'] and z3['poruch'] == []


def test_golova_slishkom_dolgo_propusk_ostaetsya(tmp_path, monkeypatch):
    f = zapis_s_brifom(tmp_path)
    monkeypatch.setattr(U, 'GOLOVA_MAKS_B', 10)
    por, polno = U.golova(str(f), 10 ** 9)
    assert not polno                                                            # не дочитали — честно «не видно», а не «задачи нет»


def test_pozicii_prosit_golovu_u_starogo_propusk_i_zapisat_snimaet(tmp_path):
    c = R.otkryt(str(tmp_path / 'r.sqlite'))
    c.execute("INSERT INTO pozicii VALUES('common','sid1',500,1)")
    c.execute("INSERT INTO pozicii VALUES('common','zhurnal',90,1)")
    c.execute("INSERT INTO pozicii VALUES('common','sid2',700,0)")
    p = R.pozicii(c, ['common'])['common']
    assert p['sid1'] == 500 and p['sid1:golova'] == 1 and 'sid2:golova' not in p and 'zhurnal:golova' not in p
    okna = [dict(panel='%1', okno='рабочий 2', sessiya='sid1', status='idle', status_ms=None, ekran=dict(dialog=False, limit=False, pusto=False, esc=False),
                 zapis=dict(poruch=[['2026-12-20T10:00:00Z', 'brif', 'Z99', []]], sob=[], vvod_ts=None, vopros_ts=None, otvet_ts=None, otvet_vopros=None,
                            poz=600, propusk=False, golova=True))]
    R.zapisat(c, '2026-12-23T07:00:00+00:00', {'common': dict(okna=okna, zhurnal=None, oshibki=[])})
    assert c.execute("SELECT propusk FROM pozicii WHERE klyuch='sid1'").fetchone() == (0,)      # раньше «липло» навсегда
    assert c.execute("SELECT zadacha, osnovanie FROM snimki WHERE sessiya='sid1'").fetchone() == ('Z99', 'nomer')
    assert 'sid1:golova' not in R.pozicii(c, ['common'])['common']
