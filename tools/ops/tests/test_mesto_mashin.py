"""Z180-ochered-s19: место на дисках всех машин в обходе. Подставные df-выводы и подставной транспорт — реальные машины, ХОД и бот не трогаются."""
import math
import os
import sys
import threading
import time

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'direktor'))
import mesto_mashin as M  # noqa: E402
import obhod_rabochie as O  # noqa: E402

GB = 1024 * 1024      # КБ в ГБ
T0 = 1_800_000_000


def g(x):
    return math.ceil(x * GB)


def df_vyvod(svobodno):
    """{путь: КБ | None} → то, что печатает komanda_df на машине (None — df не нашёл путь)."""
    out = []
    for p, kb in svobodno.items():
        out.append(f'@@@ {p}')
        out.append(f'/dev/sda1 100000000 50000000 {kb} 50% {p}' if kb is not None else f'df: {p}: No such file or directory')
    return '\n'.join(out) + '\n'


def zapusk_iz(tablitsa, zhurnal=None):
    """tablitsa: {машина: {путь: КБ|None}} | {машина: Exception|'tajmaut'|('rc', n)}."""
    def z(cel, kom):
        if zhurnal is not None:
            zhurnal.append((cel, kom))
        m = 'cpu1' if 'remlab@51.12.86.134' in kom else cel
        v = tablitsa[m]
        if v == 'tajmaut':
            return 20, ''
        if isinstance(v, Exception):
            raise v
        if isinstance(v, tuple):
            return v[1], ''
        return 0, df_vyvod(v)
    return z


def vse(kb_router=12 * GB, kb_algor=9 * GB):
    return {'router': {'/': kb_router}, 'common': {'/': 8 * GB}, 'algor': {'/': kb_algor}, 'pakardev': {'/': 30 * GB, '/mnt/hdd': 200 * GB}, 'cpu1': {'/': 15 * GB, '/mnt': 90 * GB}}


def pustoj_dir(zhurnal):
    def f(pary, raz):
        zhurnal.append((pary, raz))
        return [(t, 'записано в ХОД') for _, t in pary]
    return f


# ── границы: строго меньше 2 и меньше 5 ГБ ──
@pytest.mark.parametrize('kb,dir_,vlad', [(0, True, True), (g(1.9), True, True), (2 * GB, True, False), (g(4.9), True, False), (5 * GB, False, False), (g(5.1), False, False)])
def test_granitsy_0_1_9_2_0_4_9_5_0(kb, dir_, vlad):
    assert M.mala(kb, M.PORIG_DIREKTOR_GB) is dir_
    assert M.mala(kb, M.PORIG_VLADELEC_GB) is vlad


def test_pechat_vniz_do_desyatoj_granitsa_ne_rashoditsya():
    assert M.gb(g(1.96)) == 1.9 and M.mala(g(1.96), 2)      # печатаем 1.9 — и значок ❗❗ тоже
    assert M.gb(2 * GB) == 2.0 and not M.mala(2 * GB, 2)
    assert M.gb(0) == 0.0


def test_stroka_vid_i_metki():
    rows = M.zamer(zapusk_iz(vse(kb_algor=g(1.6), kb_router=g(12.3))))
    s = M.stroka(rows)
    assert s == 'место: router 12.3 · common 8.0 · algor 1.6 ❗❗ · pakardev / 30.0 · /mnt/hdd 200.0 · cpu1 / 15.0 · /mnt 90.0'
    assert 'algor 4.9 ❗' in M.stroka(M.zamer(zapusk_iz(vse(kb_algor=g(4.9)))))
    assert 'algor 5.0 ' in M.stroka(M.zamer(zapusk_iz(vse(kb_algor=5 * GB)))) and '5.0 ❗' not in M.stroka(M.zamer(zapusk_iz(vse(kb_algor=5 * GB))))


# ── сбои одной машины не роняют остальные ──
@pytest.mark.parametrize('plokho', ['tajmaut', Exception('ssh упал'), ('rc', 255)])
def test_sboj_odnoj_mashiny_net_dannyh_ostalnye_schitayutsya(plokho):
    t = vse()
    t['common'] = plokho
    rows = M.zamer(zapusk_iz(t))
    s = M.stroka(rows)
    assert 'common нет данных' in s and 'router 12.0' in s and 'algor 9.0' in s and '/mnt 90.0' in s


def test_nenulevoj_kod_otveta_dazhe_s_vyvodom_eto_net_dannyh():
    """ssh/df вернул ошибку, но что-то напечатал (обрезанный вывод) — верить нельзя."""
    def z(cel, kom):
        return (1, df_vyvod({'/': 50 * GB, '/mnt': 50 * GB, '/mnt/hdd': 50 * GB})) if cel == 'common' else (0, df_vyvod({'/': 9 * GB, '/mnt': 9 * GB, '/mnt/hdd': 9 * GB}))
    s = M.stroka(M.zamer(z))
    assert 'common нет данных' in s and 'router 9.0' in s


def test_net_puti_net_dannyh_tolko_u_puti():
    t = vse()
    t['pakardev'] = {'/': 30 * GB, '/mnt/hdd': None}
    s = M.stroka(M.zamer(zapusk_iz(t)))
    assert 'pakardev / 30.0 · /mnt/hdd нет данных · cpu1' in s


def test_razbor_musora_i_pustogo_vyvoda():
    assert M.razobrat('') == {} and M.razobrat(None) == {}
    assert M.razobrat('@@@ /\nмусор без колонок\n') == {'/': None}
    assert M.razobrat('@@@ /\n/dev/x 10 5 abc 50% /\n') == {'/': None}      # «Available» не число


def test_parallelno_i_bystro():
    sek = []

    def medlenno(cel, kom):
        sek.append(threading.get_ident())
        time.sleep(0.3)
        return 0, df_vyvod({'/': 10 * GB, '/mnt': 10 * GB, '/mnt/hdd': 10 * GB})
    t = time.time()
    M.zamer(medlenno)
    assert time.time() - t < 1.0 and len(set(sek)) >= 4      # 5 машин по 0,3 с подряд было бы 1,5 с


def test_cpu1_идёт_через_pakardev_с_ключом_и_одним_запросом():
    zh = []
    M.zamer(zapusk_iz(vse(), zh))
    cpu = [(c, k) for c, k in zh if 'remlab@51.12.86.134' in k]
    assert len(cpu) == 1 and cpu[0][0] == 'pakardev' and '-i ~/.ssh/remlab_azure' in cpu[0][1] and 'ConnectTimeout=3' in cpu[0][1]
    assert len(zh) == 5      # по запросу на машину, а не на путь


# ── обход: письма и повтор в час ──
def prohod(t, sost, teper, suho=False, stroki=None, bot_ok=True):
    dz, bz = [], []

    def bot(text):
        bz.append(text)
        return bot_ok
    out = M.obhod(zapusk_iz(t), stroki or [], sost, teper, suho, pustoj_dir(dz), bot)
    return out, dz, bz


def test_vyshe_5_nikomu_ne_pishem_i_stroka_est():
    out, dz, bz = prohod(vse(), {}, T0)
    assert out[0].startswith('место: ') and not dz and not bz


def test_nizhe_5_direktoru_v_hod_s_oknami_vladelcu_net():
    st = [{'mashina': 'algor', 'okno': 'work:remlab-a2'}, {'mashina': 'algor', 'okno': 'work:remlab-a9'}, {'mashina': 'common', 'okno': 'common:remlab-c1'}]
    out, dz, bz = prohod(vse(kb_algor=g(4.9)), {}, T0, stroki=st)
    assert len(dz) == 1 and dz[0][1] == M.RAZ_DIREKTOR_MIN and not bz
    kl, tx = dz[0][0][0]
    assert kl == 'mesto-dir algor /' and 'algor /' in tx and '4.9 ГБ' in tx and 'remlab-a2, remlab-a9' in tx and 'c1' not in tx


def test_nizhe_2_i_direktoru_i_vladelcu_ботом():
    out, dz, bz = prohod(vse(kb_algor=0), {}, T0, stroki=[{'mashina': 'algor', 'okno': 'work:remlab-a2'}])
    assert len(dz) == 1 and len(bz) == 1 and 'algor /' in bz[0] and '0.0 ГБ' in bz[0] and 'Disk quota exceeded' in bz[0]
    assert any('владельцу ботом — отправлено' in s for s in out)


def test_vladeltsu_ne_chashche_raza_v_2_chasa_a_pri_sboe_bota_povtor():
    sost = {}
    t = vse(kb_algor=g(1.5))
    assert len(prohod(t, sost, T0)[2]) == 1
    assert len(prohod(t, sost, T0 + 3600)[2]) == 0      # через час — рано
    assert len(prohod(t, sost, T0 + 7200)[2]) == 1      # через 2 часа — можно
    sost2 = {}
    assert len(prohod(t, sost2, T0, bot_ok=False)[2]) == 1
    assert len(prohod(t, sost2, T0 + 300, bot_ok=True)[2]) == 1      # бот не принял — ключ не ставим, следующий обход повторит


def test_para_mashina_put_otdelno():
    t = vse()
    t['pakardev'] = {'/': g(1), '/mnt/hdd': g(3)}
    sost = {}
    out, dz, bz = prohod(t, sost, T0)
    kl = sorted(p[0][0][0] for p in dz)
    assert kl == ['mesto-dir pakardev /', 'mesto-dir pakardev /mnt/hdd'] and len(bz) == 1 and 'pakardev /' in bz[0]


def test_suhoj_rezhim_chitaet_no_nichego_ne_pishet_i_ne_shlet():
    sost = {'x': 1}
    out, dz, bz = prohod(vse(kb_algor=0), sost, T0, suho=True)
    assert out[0].startswith('место: ') and 'algor 0.0 ❗❗' in out[0] and len(out) == 1 and not dz and not bz and sost == {'x': 1}


# ── замер раз в 15 мин, между замерами — прошлые значения ──
def test_zamer_raz_v_15_minut():
    zh = []
    sost = {}
    t = vse()
    M.obhod(zapusk_iz(t, zh), [], sost, T0, False, pustoj_dir([]), lambda x: True)
    n1 = len(zh)
    out, *_ = (M.obhod(zapusk_iz(t, zh), [], sost, T0 + 300, False, pustoj_dir([]), lambda x: True),)
    assert len(zh) == n1 and out[0].startswith('место: router 12.0')      # ничего не опрашивали, строка прежняя
    M.obhod(zapusk_iz(t, zh), [], sost, T0 + 900, False, pustoj_dir([]), lambda x: True)
    assert len(zh) == 2 * n1      # 15 минут прошло — замер заново


def test_alerty_идут_и_между_замерами_по_прошлому_значению():
    sost = {}
    t = vse(kb_algor=g(1.5))
    prohod(t, sost, T0)
    out, dz, bz = prohod(t, sost, T0 + 600)
    assert len(dz) == 1      # pisat_dir зовётся (свой часовой замок — внутри настоящего pisat_direktoru), опроса машин при этом нет


# ── обход: подключено ──
def test_v_obhode_podklyucheno_i_konstanta_v_odnom_meste():
    src = open(os.path.join(os.path.dirname(O.__file__), 'obhod_rabochie.py'), encoding='utf-8').read()
    assert src.count('mesto_mashin') >= 2 and src.count('MESTO_DISKI') == 0      # список — только в модуле
    assert ('router', '/') in M.MESTO_DISKI and ('cpu1', '/mnt') in M.MESTO_DISKI and ('pakardev', '/mnt/hdd') in M.MESTO_DISKI and len(M.MESTO_DISKI) == 7
    assert hasattr(O, 'mesto_mashin_obhoda')


def test_obhod_pechataet_stroku_i_suho_ne_pishet(monkeypatch, tmp_path):
    monkeypatch.setattr(M, 'zamer', lambda z, diski=M.MESTO_DISKI: [[m, p, 3 * GB] for m, p in diski])
    sost = {}
    pech = []
    O.mesto_mashin_obhoda(lambda m, k: (0, ''), [], sost, T0, True, lambda *a, **k: pytest.fail('suho пишет в ХОД'), lambda *a: pytest.fail('suho шлёт'), pech.append)
    assert pech and pech[0].startswith('место: ') and sost == {}
    assert not any(s.startswith('место ') for s in pech)
