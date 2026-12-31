"""Z2414 (доработка по CR c7, живой мутант Q14): весь круг выдачи пула (vydacha_pula_obhoda, как в test_vydacha_pula_prichiny) с одной задачей «НУЖНА ФИГМА».
Свободные окна router или c7 (common без Фигмы) → выдачи нет, в журнале отказов причина «нужна Фигма»; окно pakardev (p8) или c5 → выдана.
Падает, если убрать из vydacha_pula.py вызов Q.pometit_figma(c, zad): без пометки задача уходит любому окну. Настоящая очередь (SQLite во временной папке) и настоящий пул,
подставные — ssh/tmux и время. Живое ~/.local не трогается."""
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'direktor'))
import obhod_rabochie as O  # noqa: E402
import ochered_rabochih as Q  # noqa: E402
import raspredelenie_okon as R  # noqa: E402
import vydacha_pula as VP  # noqa: E402

VED7 = {'1': ('router', 'рабочие:r13'), '2': ('algor', 'work:remlab-a2'), '3': ('common', 'common:remlab-c2'), '4': ('common', 'common:remlab-c1'),
        '5': ('router', 'рабочие:r12'), '6': ('common', 'common:remlab-c3'), '7': ('algor', 'work:remlab-a5')}
HOD_TIHIJ = '[07:05] c2 → директору: готово\n'
LIMITY = ''.join(f'{m:<9} 10 %, сброс 6 января · данные 30 среда, 11:13 | рабочих окон 5, в ходе 0 | ОЗУ своб 3 ГБ\n' for m in ('algor', 'common', 'router', 'pakardev'))
RES = R.razobrat_limity(LIMITY)
KONF = R.proverit_konfig({})
OTKAZ_TEKST = 'нужна Фигма'


def _t(chas, minuta):
    import datetime as _dt
    from zoneinfo import ZoneInfo
    return _dt.datetime(2026, 12, 31, chas, minuta, tzinfo=ZoneInfo('Europe/London')).timestamp()


@pytest.fixture(autouse=True)
def mir(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path / 'dom'))
    monkeypatch.setenv('OCHERED_DB', str(tmp_path / 'q.sqlite'))
    monkeypatch.setenv('ZALIVKA_ZAMOK', str(tmp_path / 'zalivka.lock'))
    monkeypatch.setenv('PUL_ZHURNAL', str(tmp_path / 'pul-zhurnal.jsonl'))
    monkeypatch.setattr(R, 'VKL', str(tmp_path / 'pul.txt'))
    monkeypatch.setattr(O, 'VYDACHA_VKL', str(tmp_path / 'napr.txt'))
    monkeypatch.setattr(R, 'chitat_konfig', lambda put=None: (KONF, ''))
    (tmp_path / 'pul.txt').write_text('on\n', encoding='utf-8')
    (tmp_path / 'napr.txt').write_text('3\n', encoding='utf-8')
    return tmp_path


def okno_s(imya, mashina, n='3', mins=12):
    return dict(mashina=mashina, okno=f'work:remlab-{imya}', vid='prostoj', minuty=mins, last='', z='Z177', napravlenie=n, vedN=n)


def krug(stroki):
    zv = lambda m, k, v='': (0, LIMITY)  # noqa: E731
    zp = lambda m, k, v='': 0  # noqa: E731
    return VP.vydacha_pula_obhoda(stroki, VED7, {}, HOD_TIHIJ, zp, zv, {}, _t(3, 40), suho=False)


def zhurnal(mir):
    p = mir / 'pul-zhurnal.jsonl'
    return [json.loads(x) for x in p.read_text(encoding='utf-8').splitlines()] if p.exists() else []


def figma_zadacha():
    c = Q.otkryt()
    Q.dobavit(c, 'Z500', '3', kto='c2', prioritet=5, tekst='НУЖНА ФИГМА · залить экран в Фигму')
    return c


def sostoyanie(c):
    return c.execute("SELECT sost, ispolnitel FROM zadachi WHERE z='Z500'").fetchone()


@pytest.mark.parametrize('okna', [
    [('r4', 'router')],
    [('c7', 'common')],
    [('r4', 'router'), ('c7', 'common')],
])
def test_krug_figma_zadacha_okna_bez_figmy_vydachi_net_prichina_v_zhurnale(mir, okna):
    c = figma_zadacha()
    krug([okno_s(i, m) for i, m in okna])
    sost, ispolnitel = sostoyanie(c)
    assert sost == 'gotova' and not ispolnitel      # осталась готовой, никому не выдана
    z = zhurnal(mir)
    assert z and all(x['vydano'] == 0 and x['nazn'] == 0 for x in z)      # расчёт пула НЕ назначил (а не «назначил и vzyat_z отказал») — иначе мутант без пометки тоже проходил бы
    otsev = [o['prichina'] for x in z for o in x['otsev']]
    assert otsev and all(R.FIGMA_PRICHINA in p for p in otsev), otsev      # причина «нужна Фигма (окну router/common нельзя)» у каждого окна без Фигмы


@pytest.mark.parametrize('imya,mashina', [('p8', 'pakardev'), ('c5', 'common')])
def test_krug_figma_zadacha_okno_s_figmoj_poluchaet(mir, imya, mashina):
    c = figma_zadacha()
    krug([okno_s(imya, mashina)])
    sost, ispolnitel = sostoyanie(c)
    assert sost == 'vzyata' and ispolnitel == imya
    z = zhurnal(mir)
    assert z and z[0]['vydano'] == 1 and z[0]['otkazy'] == []


def test_krug_figma_zadacha_router_i_okno_s_figmoj_beryot_tolko_okno_s_figmoj(mir):
    c = figma_zadacha()
    krug([okno_s('r4', 'router'), okno_s('c7', 'common'), okno_s('p8', 'pakardev')])
    sost, ispolnitel = sostoyanie(c)
    assert sost == 'vzyata' and ispolnitel == 'p8'
