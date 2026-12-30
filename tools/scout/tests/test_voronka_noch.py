"""Z518-s3 · обёртка ночного замера воронки (`tools/scout/voronka_noch.py`): рубильник ВЫКЛ, три исхода (норма / нет выборки / замер упал), одна строка в ХОД.
Замер подменён (`zamer=`), базы, сети и боевых папок нет: всё в tmp_path."""
from __future__ import annotations

import datetime
import json
import os

from tools.scout import voronka_noch as N

UTC = datetime.timezone.utc
ZIMA = datetime.datetime(2026, 12, 30, 3, 5, tzinfo=UTC)      # Лондон зимой = UTC


def pravila(tmp_path, enabled=True) -> str:
    p = tmp_path / 'voronka-noch.json'
    p.write_text(json.dumps({'enabled': enabled}), encoding='utf-8')
    return str(p)


def vyborka(tmp_path) -> str:
    p = tmp_path / 'vyborka.tsv'
    p.write_text('id\tmagazin\ttip\n1:1\tm.ru\tдиван\n', encoding='utf-8')
    return str(p)


def zamer_json(out: str, proshli: int, n: int = 1000, sha: str = 'aa', obryv: dict | None = None) -> None:
    os.makedirs(out, exist_ok=True)
    doc = {'versiya': 'voronka-v1', 'vyborka_sha256': sha,
           'itog': {'n': n, 'proshli_1_6': proshli, 'pervyj_obryv': obryv if obryv is not None else {'прошёл 1–6': proshli, 'E3: нет вырезки': 300}}}
    with open(os.path.join(out, 'zamer.json'), 'w', encoding='utf-8') as f:
        json.dump(doc, f, ensure_ascii=False)


def podmena(proshli: int, sha: str = 'aa', rc: int = 0, vyzovy: list | None = None):
    def zamer(arg):
        if vyzovy is not None:
            vyzovy.append(arg)
        out = arg[arg.index('--out') + 1]
        zamer_json(out, proshli, sha=sha)
        return rc
    return zamer


def zapusk(tmp_path, zamer, hod=True, doppolnit=(), enabled=True, vyb=None):
    out = str(tmp_path / 'out')
    hodf = str(tmp_path / 'hod.txt')
    arg = ['--vyborka', vyb or vyborka(tmp_path), '--out', out, *(['--hod', hodf] if hod else []), *doppolnit]
    rc = N.zapustit(arg, zamer=zamer, rules=pravila(tmp_path, enabled), seychas=ZIMA)
    stroki = open(hodf, encoding='utf-8').read().splitlines() if os.path.exists(hodf) else []
    return rc, stroki, out


# --- рубильник ----------------------------------------------------------------------------------------------------------
def test_rubilnik_po_umolchaniyu_vykl():
    assert json.load(open(N.RULES, encoding='utf-8'))['enabled'] is False
    assert N.rubilnik() is False


def test_vykl_nichego_ne_delaet(tmp_path):
    vyz: list = []
    rc, stroki, out = zapusk(tmp_path, podmena(133, vyzovy=vyz), enabled=False)
    assert rc == 0 and stroki == [] and vyz == [] and not os.path.exists(out)


def test_vykl_no_prinuditelno_rabotaet(tmp_path):
    rc, stroki, _ = zapusk(tmp_path, podmena(133), enabled=False, doppolnit=['--prinuditelno'])
    assert rc == 0 and len(stroki) == 1


def test_net_ili_bityj_fajl_pravil_eto_vykl(tmp_path):
    assert N.rubilnik(str(tmp_path / 'net.json')) is False
    p = tmp_path / 'bitoj.json'
    p.write_text('{не json', encoding='utf-8')
    assert N.rubilnik(str(p)) is False
    p.write_text(json.dumps({'enabled': 'true'}), encoding='utf-8')      # не булево true — не включает
    assert N.rubilnik(str(p)) is False


# --- три исхода ---------------------------------------------------------------------------------------------------------
def test_norma_pervyj_zamer(tmp_path):
    rc, stroki, _ = zapusk(tmp_path, podmena(133))
    assert rc == 0 and len(stroki) == 1
    s = stroki[0]
    assert s.startswith('03:05 воронка-ночь №7:') and '133 из 1000 (13,3 %)' in s and 'прошлого прогона нет' in s and 'E3: нет вырезки — 300' in s


def test_norma_bylo_stalo(tmp_path):
    zapusk(tmp_path, podmena(133))
    rc, stroki, _ = zapusk(tmp_path, podmena(150))
    assert rc == 0 and len(stroki) == 2
    assert 'было→стало 133→150 (+17)' in stroki[1] and '150 из 1000 (15,0 %)' in stroki[1]
    rc, stroki, _ = zapusk(tmp_path, podmena(150))
    assert 'было→стало 150→150' in stroki[2] and '(+' not in stroki[2].split('было→стало')[1].split('·')[0]


def test_norma_vyborka_drugaya(tmp_path):
    zapusk(tmp_path, podmena(133, sha='aa'))
    rc, stroki, _ = zapusk(tmp_path, podmena(140, sha='bb'))
    assert rc == 0 and 'ВЫБОРКА ДРУГАЯ' in stroki[1] and 'было→стало' not in stroki[1]


def test_net_vyborki(tmp_path):
    vyz: list = []
    rc, stroki, out = zapusk(tmp_path, podmena(133, vyzovy=vyz), vyb=str(tmp_path / 'net-takoj.tsv'))
    assert rc == 3 and vyz == [] and not os.path.exists(out)
    assert len(stroki) == 1 and '❗' in stroki[0] and 'НЕ выполнен' in stroki[0] and 'net-takoj.tsv' in stroki[0]
    assert str(tmp_path) not in stroki[0]                       # в строку — только имя файла, не путь


def test_zamer_upal_isklyuchenie(tmp_path):
    zapusk(tmp_path, podmena(133))
    zamer_do = open(os.path.join(str(tmp_path / 'out'), 'zamer.json'), encoding='utf-8').read()

    def upal(arg):
        raise RuntimeError('база не ответила')
    rc, stroki, out = zapusk(tmp_path, upal)
    assert rc == 4 and '❗' in stroki[-1] and 'УПАЛ' in stroki[-1] and 'RuntimeError' in stroki[-1] and 'база не ответила' in stroki[-1]
    assert open(os.path.join(out, 'zamer.json'), encoding='utf-8').read() == zamer_do        # прежний итог не тронут


def test_zamer_upal_kod_ne_nol(tmp_path):
    rc, stroki, _ = zapusk(tmp_path, podmena(133, rc=2))
    assert rc == 4 and 'код 2' in stroki[0]


def test_zamer_vernul_nol_no_bez_itoga(tmp_path):
    rc, stroki, _ = zapusk(tmp_path, lambda arg: 0)
    assert rc == 4 and 'итога zamer.json нет' in stroki[0]


# --- что уходит замеру и в ХОД ------------------------------------------------------------------------------------------
def test_peredayutsya_argumenty_zamera(tmp_path):
    vyz: list = []
    zapusk(tmp_path, podmena(133, vyzovy=vyz), doppolnit=['--ozhidaemo', '1000'])
    assert vyz[0][vyz[0].index('--ozhidaemo') + 1] == '1000'
    assert vyz[0][vyz[0].index('--vyborka') + 1].endswith('vyborka.tsv')
    vyz.clear()
    zapusk(tmp_path, podmena(133, vyzovy=vyz))
    assert '--ozhidaemo' not in vyz[0]


def test_odna_stroka_dopisyvaetsya_k_hod(tmp_path):
    hodf = tmp_path / 'hod.txt'
    hodf.write_text('старая строка\n', encoding='utf-8')
    rc, stroki, _ = zapusk(tmp_path, podmena(133))
    assert rc == 0 and stroki == ['старая строка', stroki[1]] and len(stroki) == 2


def test_bez_hod_tolko_pechat(tmp_path, capsys):
    rc, stroki, _ = zapusk(tmp_path, podmena(133), hod=False)
    assert rc == 0 and stroki == [] and '133 из 1000' in capsys.readouterr().out


def test_vremya_london_leto(tmp_path):
    leto = datetime.datetime(2026, 7, 1, 12, 0, tzinfo=UTC)         # BST = UTC+1
    assert N.vremya(leto) == '13:00' and N.vremya(ZIMA) == '03:05'


def test_nevernye_argumenty():
    assert N.zapustit(['--out', 'x']) == 2


# --- чистота кода и правил ----------------------------------------------------------------------------------------------
def test_v_kode_net_putej_otchetov():
    istochnik = open(N.__file__, encoding='utf-8').read() + open(N.RULES, encoding='utf-8').read()
    assert 'remlab-logs' not in istochnik and 'T-2026' not in istochnik
