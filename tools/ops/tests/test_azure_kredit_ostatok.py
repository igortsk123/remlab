"""Z153-n2: остаток кредита Azure (tools/azure/stupen/kredit_ostatok.py) — без сети и без ключей."""
import json
import os
import sys
from datetime import date

KORNI = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
sys.path.insert(0, os.path.join(KORNI, 'tools', 'azure', 'stupen'))
import kredit_ostatok as K  # noqa: E402

SEG = date(2026, 12, 30)


def tabl(**dni):
    """tabl(d21=10, d22=20) → {'2026-12-21': {'S': 10}, …} (один сервис на день)"""
    return {f'2026-12-{k[1:]}': {'S': v} for k, v in dni.items()}


def test_dopushchenie_5000_s_21_12_bez_zapisi():
    r = K.raschet(tabl(d21=10, d22=20, d23=30), {}, SEG)
    assert r['istochnik'] == 'dopushchenie' and r['osnova'] == 5000
    assert r['rashod_posle'] == 60 and r['ostatok'] == 4940


def test_zapisannyj_ostatok_schitaet_tolko_dni_posle_ego_daty():
    p = {'kredit_ostatok': 4000, 'kredit_data': '2026-12-22'}
    r = K.raschet(tabl(d21=10, d22=20, d23=30, d24=40), p, SEG)
    assert r['istochnik'] == 'zapisan' and r['rashod_posle'] == 70 and r['ostatok'] == 3930


def test_temp_srednee_poslednih_7_dnej_i_hvatit_do():
    t = {f'2026-12-{d:02d}': {'S': 10.0} for d in range(21, 31)}     # 10 дней по 10
    t['2026-12-30'] = {'S': 80.0}
    r = K.raschet(t, {'kredit_konec': '2027-01-10'}, SEG)
    assert r['temp'] == round((10 * 6 + 80) / 7, 2)
    assert r['hvatit'] is True and r['konec_istochnik'] == 'porogi'
    assert date.fromisoformat(r['hvatit_do']) > date(2027, 1, 10)


def test_kredit_konchitsya_ranshe_sroka():
    t = {f'2026-12-{d:02d}': {'S': 300.0} for d in range(21, 31)}
    r = K.raschet(t, {}, SEG)               # 3000/сут × 10 дней — остаток 2000, темп 300 → ~6 дней
    assert r['ostatok'] == 2000 and r['hvatit'] is False
    assert date.fromisoformat(r['hvatit_do']) < date(2027, 9, 17)
    assert '❗' in K.stroka(r) and 'раньше срока' in K.stroka(r)


def test_net_tablicy_ostatka_net_i_ne_pridumyvaem():
    r = K.raschet({}, {}, SEG)
    assert r['net_dannyh'] and r['ostatok'] is None and r['temp'] is None
    assert 'нельзя' in K.stroka(r)


def test_nulevoj_temp_ne_delit_na_nol():
    r = K.raschet(tabl(d28=0, d29=0), {}, SEG)
    assert r['temp'] == 0 and r['hvatit'] is None and r['hvatit_do'] is None
    assert 'хватит с запасом' in K.stroka(r)


def test_mereshchiesya_dannye_pomecheny():
    r = K.raschet(tabl(d21=10, d22=10), {}, SEG)        # последний день 22.12, сегодня 30.12
    assert r['dannye_starye'] is True and 'не обновлялась' in K.stroka(r)


def test_staraya_zapis_i_dopushchenie_chestno_nazvany():
    s_dop = K.stroka(K.raschet(tabl(d29=10), {}, SEG))
    assert 'допущение' in s_dop and '5 000' in s_dop
    s_star = K.stroka(K.raschet(tabl(d29=10), {'kredit_ostatok': 4000, 'kredit_data': '2026-12-01'}, SEG))
    assert 'давно не сверяли' in s_star and 'допущение «5000' not in s_star


def test_musor_v_tablice_ne_ronyaet():
    t = {'ne-data': {'S': 1}, '2026-12-29': {'S': 'x', 'T': 5, 'U': True}}
    r = K.raschet(t, {}, SEG)
    assert r['rashod_posle'] == 5


def test_zapis_i_main_proba_ne_pishet(tmp_path):
    st = tmp_path / 'st'
    st.mkdir()
    (st / 'den_servis.json').write_text(json.dumps(tabl(d28=10, d29=20)), encoding='utf-8')
    vyvod = []
    kod = K.main(['--state', str(st), '--porogi', str(tmp_path / 'net.json'), '--proba'], segodnya=SEG, pechat=vyvod.append)
    assert kod == 0 and not (st / 'kredit.json').exists() and 'Кредит Azure' in vyvod[0]
    K.main(['--state', str(st), '--porogi', str(tmp_path / 'net.json'), '--stroka'], segodnya=SEG, pechat=vyvod.append)
    d = json.loads((st / 'kredit.json').read_text(encoding='utf-8'))
    assert d['ostatok'] == 4970 and d['stroka'] == vyvod[1] and not (st / 'kredit.json.tmp').exists()


def test_main_bez_tablicy_kod_3(tmp_path):
    vyvod = []
    kod = K.main(['--state', str(tmp_path), '--porogi', str(tmp_path / 'net.json'), '--proba'], segodnya=SEG, pechat=vyvod.append)
    assert kod == 3


def test_granica_hvatit_do_rovno_v_den_konca():
    from datetime import timedelta
    r0 = K.raschet(tabl(d29=10), {}, SEG)            # остаток 4990, темп 10 → 499 дней от 29.12
    konec = date(2026, 12, 29) + timedelta(days=499)
    assert r0["hvatit_do"] == konec.isoformat()
    assert K.raschet(tabl(d29=10), {"kredit_konec": konec.isoformat()}, SEG)["hvatit"] is True
    assert K.raschet(tabl(d29=10), {"kredit_konec": (konec + timedelta(days=1)).isoformat()}, SEG)["hvatit"] is False
