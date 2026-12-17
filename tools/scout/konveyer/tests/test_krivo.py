"""Автопроверка «криво» (владелец TG 2919–2928): низ, вертикаль, грани, фасад. Без сети и без Blender: модели — ящики из вершин.
    pytest tools/scout/konveyer/tests/test_krivo.py"""
import json
import math
import os
import sys
import types

import numpy as np
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..', '..', '..'))
sys.path.insert(0, ROOT)
sys.path.append(os.path.join(ROOT, 'tools', 'scout'))
import remlab_tmp  # noqa: E402
remlab_tmp.use('test_krivo')

from tools.scout.konveyer import kontrakt as K  # noqa: E402
from tools.scout.konveyer import krivo as KR  # noqa: E402
from tools.scout.konveyer import shag_forma as F  # noqa: E402
from tools.scout.konveyer import stranica_konvejerov as SK  # noqa: E402


def yashchik(dx=1.0, dy=0.8, dz=0.4, n=6):
    """Корпус из мелких треугольников: крышка, дно и четыре стенки."""
    V, Fc = [], []
    g = np.linspace(-0.5, 0.5, n + 1)
    for os_, znak in ((0, -1), (0, 1), (1, -1), (1, 1), (2, -1), (2, 1)):
        a, b = [i for i in range(3) if i != os_]
        nachalo = len(V)
        for u in g:
            for v in g:
                p = [0.0, 0.0, 0.0]
                p[os_], p[a], p[b] = 0.5 * znak, u, v
                V.append(p)
        for i in range(n):
            for j in range(n):
                k = nachalo + i * (n + 1) + j
                Fc += [[k, k + n + 1, k + 1], [k + 1, k + n + 1, k + n + 2]]
    V = np.array(V) * [dx, dy, dz]
    V[:, 1] += dy / 2
    return V, np.array(Fc)


def povernut(V, os_, grad):
    a = math.radians(grad)
    c, s = math.cos(a), math.sin(a)
    i, j = [k for k in range(3) if k != os_]
    M = np.eye(3)
    M[i, i] = M[j, j] = c
    M[i, j], M[j, i] = -s, s
    return V @ M.T


def chem(V, Fc):
    return ' | '.join(KR.prichiny(KR.zamer(V, Fc)))


def test_rovnyj_yashchik_prohodit():
    assert chem(*yashchik()) == ''


def test_naklon_na_6_gradusov_ne_prohodit_a_na_2_prohodit():
    V, Fc = yashchik()
    why = chem(povernut(V, 2, 6.0), Fc)
    assert 'корпус наклонён' in why and 'грани под углом' in why and 'низ не на полу' in why
    assert chem(povernut(V, 2, 1.0), Fc) == ''


def test_povernutyj_fasad_ne_prohodit():
    V, Fc = yashchik()
    assert chem(povernut(V, 1, 15.0), Fc) == 'фасад повёрнут (15°)'
    assert chem(povernut(V, 1, 4.0), Fc) == ''


def test_fasad_tolko_kogda_oba_zamera_soglasny():
    d = {'plan_grad': 30.0, 'zerkalo_grad': 1.0}                     # угловая или круглая: план повёрнут, зеркало — нет
    assert KR.prichiny(d) == []
    assert KR.prichiny({'plan_grad': 12.0, 'zerkalo_grad': -20.0}) == []
    assert KR.prichiny({'plan_grad': -18.0, 'zerkalo_grad': -28.0}) == ['фасад повёрнут (18°)']


def test_porogi_po_zameru_vladelca():
    """Числа 4 кривых владельца (замер 14.12) — не проходят; годные с самыми большими числами — проходят."""
    for korp, dolya, gor, gd in ((3.62, 0.93, 4.68, 0.17), (7.06, 0.79, 7.05, 0.5), (7.01, 0.97, 6.91, 0.3), (5.23, 0.59, 5.97, 0.39)):
        assert KR.prichiny({'korpus_grad': korp, 'korpus_dolya': dolya, 'grani_grad': gor, 'grani_dolya': gd})
    for korp, dolya, gor, gd in ((3.67, 0.45, 3.9, 0.32), (3.19, 0.95, 3.26, 0.49), (0.0, 0.93, 13.13, 0.02)):
        assert KR.prichiny({'korpus_grad': korp, 'korpus_dolya': dolya, 'grani_grad': gor, 'grani_dolya': gd}) == []


def test_ne_prochitalos_eto_ne_rovno(tmp_path):
    d = KR.izmerit(str(tmp_path / 'net.glb'))
    assert 'oshibka' in d and KR.prichiny(d)[0].startswith('наклон не измерен')


def _rez(tmp_path, monkeypatch, zamer):
    put = tmp_path / 'm.glb'
    put.write_bytes(b'x')
    monkeypatch.setattr(KR, 'izmerit', lambda p, R=None, posle_dovorota=False: zamer)
    return K.Rezultat('proshla', vyhod={'glb_forma': str(put)}, chisla={'polosa': 'godna'})


def test_shag_forma_krivaya_reshaet_glaz(tmp_path, monkeypatch):
    rez = _rez(tmp_path, monkeypatch, {'korpus_grad': 6.0, 'korpus_dolya': 0.9})
    F.proverka_krivo(rez, {'role': 'комод'}, types.SimpleNamespace(postavlen_pri_neproverennom=False), status_glazom='ne_proshla')
    assert rez.status == 'ne_proshla' and rez.chisla['polosa'] == 'glazom' and 'криво: корпус наклонён (6.0°)' in rez.prichina and K.na_proverke is not None
    rovnaya = _rez(tmp_path, monkeypatch, {'korpus_grad': 0.5, 'korpus_dolya': 0.9})
    F.proverka_krivo(rovnaya, {'role': 'комод'}, types.SimpleNamespace(postavlen_pri_neproverennom=False))
    assert rovnaya.status == 'proshla' and rovnaya.chisla['polosa'] == 'godna'


def _versiya(tmp_path, monkeypatch, zamer):
    (tmp_path / 'modeli').mkdir(exist_ok=True)
    (tmp_path / 'modeli' / 'm.glb').write_bytes(b'x')
    vyzovy = []
    monkeypatch.setattr(KR, 'izmerit', lambda p, R=None, posle_dovorota=False: vyzovy.append(p) or zamer)
    return {'pokaz': 'modeli/m.glb', 'vid': 'ok', 'odobrena': True, 'resheno': '2026-12-13 10:00', 'povorot': None}, vyzovy


def test_stranica_prezhnij_goden_ne_snimaet_a_novyj_snimaet(tmp_path, monkeypatch):
    v, vyzovy = _versiya(tmp_path, monkeypatch, {'korpus_grad': 7.0, 'korpus_dolya': 0.9})
    SK.proverit_krivo(v, str(tmp_path))
    assert v['krivo_avto'] == ['корпус наклонён (7.0°)'] and SK.vid_tovara([v]) == 'proverka' and 'На проверке: криво' in SK.podpis_postavki(v)
    v['resheno'] = '2026-12-14 12:00'
    SK.proverit_krivo(v, str(tmp_path))
    assert v['krivo_avto'] == [] and SK.vid_tovara([v]) == 'ok' and len(vyzovy) == 1          # замер помнится


def test_stranica_neschitannyj_goden_ob_yasnyaetsya_na_kartochke(tmp_path, monkeypatch):
    v, _ = _versiya(tmp_path, monkeypatch, {'korpus_grad': 7.0, 'korpus_dolya': 0.9})
    SK.proverit_krivo(v, str(tmp_path))
    assert 'сказан 2026-12-13 10:00, до проверки' in SK.podpis_postavki(v)
    v['resheno'] = ''
    SK.proverit_krivo(v, str(tmp_path))
    assert 'записан без времени (нет kogda)' in SK.podpis_postavki(v)
    v['odobrena'] = False                                          # «годен» нет — объяснять нечего
    SK.proverit_krivo(v, str(tmp_path))
    assert '«Годен» уже есть' not in SK.podpis_postavki(v)


def test_vremya_razovogo_lista_beryotsya_u_istochnika(tmp_path):
    list_ = tmp_path / 'itogi.jsonl'
    list_.write_text('{"nomer": "1:1", "sha_glb": "aaaaaaaaaaaa", "kto": "директор", "itog": "годен"}\n'
                     '{"nomer": "1:2", "sha_glb": "bbbbbbbbbbbb", "kogda": "2026-12-15 01:00"}\n{"nomer": "1:3"}\n', encoding='utf-8')
    z = [x for x, _ in SK.stroki_itogov({'itogi': [{'fajly': str(list_), 'kogda': '2026-12-14 15:47'}]})]
    assert [x.get('kogda') for x in z] == ['2026-12-14 15:47', '2026-12-15 01:00', None]
    assert [x.get('kogda') for x, _ in SK.stroki_itogov({'itogi': [str(list_)]})] == [None, '2026-12-15 01:00', None]


def test_stranica_brak_cheloveka_ostayotsya_brakom_i_vybor_versii_tot_zhe(tmp_path, monkeypatch):
    v, _ = _versiya(tmp_path, monkeypatch, {'korpus_grad': 7.0, 'korpus_dolya': 0.9})
    v.update(vid='brak', odobrena=False)
    SK.proverit_krivo(v, str(tmp_path))
    assert SK.vid_tovara([v]) == 'brak' and '<b>Криво</b>' in SK.podpis_postavki(v)
    staraya, novaya = {'sha': 'a', 'vid': 'ok', 'odobrena': False, 'kogda': 1}, {'sha': 'b', 'vid': 'ok', 'odobrena': False, 'kogda': 2, 'krivo_avto': ['x']}
    assert SK.pokazat({'versii': {'a': staraya, 'b': novaya}}) == [novaya]      # пометка не подменяет модель прежней


def test_porogi_iz_fajla_pravil():
    R = KR.pravila()
    assert R['opora_max_grad'] == 3.0 and KR.prichiny({'opora_grad': 1.9}) == [] and KR.prichiny({'opora_grad': 8.0}) == ['низ не на полу (8.0°)']


def test_stranica_myagkoe_i_sdelannoe_kodom_ne_merim(tmp_path, monkeypatch):
    for lishnee in ({'myagkij': True}, {'komnata': True}, {'gruppa': 'zerkalo'}):
        v, vyzovy = _versiya(tmp_path, monkeypatch, {'korpus_grad': 7.0, 'korpus_dolya': 0.9})
        v.update(lishnee)
        SK.proverit_krivo(v, str(tmp_path))
        assert v['krivo_avto'] == [] and not vyzovy, lishnee


# ── доворот в сам файл (директор 14.12 08:26) и тесты из замечания 5 Astra ──

def _glb(tmp_path, V, Fc, imya='m.glb'):
    import trimesh
    put = str(tmp_path / imya)
    trimesh.Trimesh(vertices=V, faces=Fc, process=False).export(put)
    return put


def test_dovorot_vyravnivaet_naklon_i_fasad_a_rovnoe_ne_trogaet():
    V, Fc = yashchik()
    assert np.allclose(KR.dovorot(V, Fc), np.eye(3))
    for krivoj in (povernut(V, 2, 8.0), povernut(V, 0, -12.0), povernut(V, 1, 15.0), povernut(povernut(V, 1, -12.0), 2, 7.0)):
        M = KR.dovorot(krivoj, Fc)
        assert KR.prichiny(KR.zamer(krivoj @ M.T, Fc)) == []


def test_dovorot_zapisan_v_fajl_i_vtoroj_raz_ne_pishetsya(tmp_path):
    from tools.scout.konveyer import na_polu as NP
    V, Fc = yashchik()
    put = _glb(tmp_path, povernut(V, 2, 9.0), Fc)
    assert 'корпус наклонён' in ' '.join(KR.prichiny(KR.izmerit(put)))
    assert KR.prichiny(KR.izmerit(put, posle_dovorota=True)) == []
    M, sboj = KR.dovorot_fajla(put)
    assert sboj == '' and M is not None and NP.dovernut(put, M) and NP.dovernut_li(put)
    assert KR.prichiny(KR.izmerit(put)) == [] and abs(float(NP.vershiny(put)[:, 1].min())) < 1e-5
    assert not NP.dovernut(put, M)
    NP.postavit(put, [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]])           # копия страницы оборачивает узел файла своим
    assert NP.dovernut_li(put)


def test_upak_dovorachivaet_otdannye_fajly(tmp_path):
    from tools.scout.konveyer import shag_upak as U
    V, Fc = yashchik()
    glb, tel = _glb(tmp_path, povernut(V, 2, 9.0), Fc), _glb(tmp_path, povernut(V, 2, 9.0), Fc, 'tel.glb')
    rez = K.Rezultat('proshla', vyhod={'glb': glb, 'glb_tel': tel})
    U._rovno(rez, types.SimpleNamespace(), None)
    assert rez.status == 'proshla' and rez.chisla['dovorot_grad'] == 9.0
    assert KR.prichiny(KR.izmerit(glb)) == [] and KR.prichiny(KR.izmerit(tel)) == []


def test_upak_sboj_izmeritelya_ne_ostavlyaet_uspeh(tmp_path):
    from tools.scout.konveyer import shag_upak as U
    put = tmp_path / 'bityj.glb'
    put.write_bytes(b'ne glb')
    rez = K.Rezultat('proshla', vyhod={'glb': str(put)})
    U._rovno(rez, types.SimpleNamespace(), None)
    assert rez.status == 'ne_proshla' and rez.chisla['polosa'] == 'glazom' and 'наклон не измерен' in rez.prichina and rez.vyhod == {'glb': str(put)}
    rez.proverit()


def test_sboj_prezhnego_izmeritelya_naklona_eto_glaz(tmp_path, monkeypatch):
    import mesh_rovno_razmer as RR
    put = tmp_path / 'm.glb'
    put.write_bytes(b'x')

    def padaet(*a, **k):
        raise RuntimeError('нет gltfpack')
    monkeypatch.setattr(RR, 'flatten', padaet)
    rez = K.Rezultat('proshla', vyhod={'glb_forma': str(put)}, chisla={'polosa': 'godna'})
    F.proverka_naklona(rez, {'role': 'комод'}, types.SimpleNamespace(postavlen_pri_neproverennom=False), status_glazom='ne_proshla')
    assert rez.status == 'ne_proshla' and rez.chisla['polosa'] == 'glazom' and 'наклон не измерен' in rez.prichina


def test_ne_provereno_s_formoj_ne_teryaet_model(tmp_path, monkeypatch):
    """к3–к5 (`postavlen_pri_neproverennom` False): «не проверено» + glb_forma договор отвергал, и модель пропадала."""
    rez = _rez(tmp_path, monkeypatch, {'korpus_grad': 6.0, 'korpus_dolya': 0.9})
    novyj = tmp_path / 'glb_postavlen.glb'
    F.proverka_krivo(rez, {'role': 'комод'}, types.SimpleNamespace(postavlen_pri_neproverennom=False, novyj_put=lambda i: str(novyj)))
    rez.proverit()
    assert rez.status == 'ne_provereno' and rez.vyhod == {'glb_postavlen': str(novyj)} and novyj.is_file()


def test_volnistaya_kryshka_pri_rovnom_korpuse():
    V, Fc = yashchik(n=12)
    W = V.copy()
    verh = np.isclose(W[:, 1], W[:, 1].max())
    W[verh, 1] += 0.012 * np.sin(W[verh, 0] * 50)
    d = KR.zamer(W, Fc)
    assert d['korpus_grad'] < 3.5 and any('грани под углом' in p for p in KR.prichiny(d))


def test_stranica_ne_izmerilos_ne_krivo_i_ne_molchit(tmp_path, monkeypatch):
    (tmp_path / 'm.glb').write_bytes(b'ne glb')
    v = {'pokaz': 'm.glb', 'vid': 'ok'}
    SK.proverit_krivo(v, str(tmp_path))
    assert v['krivo_avto'] == [] and v['krivo_net_zamera'] and v['krivo_klyuch'] is None
    assert 'наклон не измерен' in SK.podpis_postavki(v)


def test_dovorot_ne_portit_korpus_radi_niza():
    V, Fc = yashchik()
    dno = V[:, 1] < 1e-9
    V[dno, 1] += (V[dno, 0] + 0.5) * math.tan(math.radians(8.0))          # дно скошено, корпус и крышка ровные
    bylo = KR.zamer(V, Fc, fasad=False)
    stalo = KR.zamer(V @ KR.dovorot(V, Fc).T, Fc, fasad=False)
    R = KR.pravila()
    for k, p in (("korpus_grad", R["korpus_max_grad"]), ("grani_grad", R["grani_max_grad"])):
        assert (stalo[k] or 0) <= max(bylo[k] or 0, p) + 0.2, (k, bylo, stalo)


def test_stranica_ne_povorachivaet_vtoroj_raz_to_chto_zapisano_v_fajle(tmp_path):
    from tools.scout.konveyer import na_polu as NP
    from tools.scout.konveyer import postavit as PS
    V, Fc = yashchik()
    syroj = _glb(tmp_path, povernut(V, 1, 15.0), Fc, 'syroj.glb')
    put = _glb(tmp_path, povernut(V, 1, 15.0), Fc)
    assert NP.zapisannyj_povorot(put) is None
    M, _ = KR.dovorot_fajla(put)
    assert NP.dovernut(put, M) and np.allclose(NP.zapisannyj_povorot(put), M, atol=1e-6)
    v_fajle = math.degrees(PS.yaw_iz(M))
    assert abs(abs(v_fajle) - 15.0) < 1.0
    vv = NP.vershiny(put)
    for yaw in (v_fajle, v_fajle + 90.0, v_fajle + 2.0):
        assert SK.ugol_po_foto(yaw, NP.zapisannyj_povorot(put), vv, syroj, True) == 0.0
    assert abs(SK.ugol_po_foto(44.0, PS.vokrug_y(math.radians(-44.0)), vv, syroj, True)) == 90.0      # на стыке четвертей — не боком
    assert SK.ugol_po_foto(None, M, vv, syroj, True) is None
    assert SK.ugol_po_foto(15.0, None, NP.vershiny(syroj), None, False) == 15.0


# ── otvet-42: решение человека и посчитанный платный шаг «криво» не доворачивает ──

NOMER = '112923:4242424242424242'


def _tovar_s_pasportom(tmp_path, monkeypatch, itog=None, dollary=0.0):
    """Наклонённая модель в папке товара: паспорт с формой и шагом после неё, строка человека о ней (или ни одной)."""
    from tools.scout.konveyer import reshenie_cheloveka as RC
    V, Fc = yashchik()
    glb = _glb(tmp_path, povernut(V, 2, 9.0), Fc)
    sha = K.sha_fayla(glb)
    shagi = [{'imya': 'forma', 'status': 'proshla', 'vyhod': {'glb_forma': ['m.glb', sha]}},
             {'imya': 'chasti', 'status': 'proshla' if dollary else 'ne_primenyaetsya', 'dollary': dollary, 'vyhod': {}}]
    (tmp_path / 'pasport.json').write_text(json.dumps({'nomer': NOMER, 'shagi': shagi}), encoding='utf-8')
    stroki = [{'nomer': NOMER, 'itog': itog, 'kto': 'директор', 'sha_glb': sha[:12]}] if itog else []
    (tmp_path / 'itogi.jsonl').write_text(''.join(json.dumps(z, ensure_ascii=False) + '\n' for z in stroki), encoding='utf-8')
    n = tmp_path / 'konvejery.json'
    n.write_text(json.dumps({'shtatnaya': str(tmp_path / 'stranica'), 'konvejery': [{'klyuch': 'k1', 'itogi': [str(tmp_path / 'itogi.jsonl')]}]}), encoding='utf-8')
    monkeypatch.setattr(RC.SK, 'NASTROJKA', str(n))
    return types.SimpleNamespace(nomer=NOMER, papka=str(tmp_path), fayly={}, postavlen_pri_neproverennom=False), glb, sha


@pytest.mark.parametrize('itog, dollary, status', [('годен', 0.0, 'proshla'), ('брак', 0.0, 'ne_proshla'), (None, 0.2, 'ne_proshla')])
def test_upak_ne_dovorachivaet_s_resheniem_cheloveka_i_platnym_shagom(tmp_path, monkeypatch, itog, dollary, status):
    from tools.scout.konveyer import shag_upak as U
    tovar, glb, sha = _tovar_s_pasportom(tmp_path, monkeypatch, itog, dollary)
    rez = K.Rezultat('proshla', vyhod={'glb': glb})
    U._rovno(rez, tovar, None)
    assert K.sha_fayla(glb) == sha and 'dovorot_grad' not in rez.chisla and rez.chisla['bez_dovorota']   # файл тот же — решение и платный вход на месте
    assert rez.status == status and KR.prichiny(rez.chisla['krivo'])                                      # пометка есть
    assert ('krivo_ostavleno' in rez.chisla) is (itog == 'годен')


def test_upak_bez_resheniya_i_platnogo_dovorachivaet(tmp_path, monkeypatch):
    from tools.scout.konveyer import shag_upak as U
    tovar, glb, sha = _tovar_s_pasportom(tmp_path, monkeypatch)
    rez = K.Rezultat('proshla', vyhod={'glb': glb})
    U._rovno(rez, tovar, None)
    assert K.sha_fayla(glb) != sha and rez.chisla['dovorot_grad'] == 9.0 and rez.status == 'proshla'


@pytest.mark.parametrize('itog, dollary', [('годен', 0.0), (None, 0.2)])
def test_forma_s_resheniem_cheloveka_i_platnym_shagom_tolko_pomechaet(tmp_path, monkeypatch, itog, dollary):
    tovar, glb, sha = _tovar_s_pasportom(tmp_path, monkeypatch, itog, dollary)
    rez = K.Rezultat('proshla', vyhod={'glb_forma': glb}, chisla={'polosa': 'godna'})
    F.proverka_krivo(rez, {'role': 'комод'}, tovar)
    assert rez.status == 'proshla' and rez.vyhod == {'glb_forma': glb} and K.sha_fayla(glb) == sha and 'по замеру криво' in rez.chisla['krivo_ostavleno']


def test_upak_uzhe_dovernutuyu_dovorachivaet_snova(tmp_path, monkeypatch):
    """Человек принял довёрнутую модель: пересчёт упаковки обязан дать тот же поворот, а не вернуть кривую."""
    from tools.scout.konveyer import shag_upak as U
    tovar, glb, sha = _tovar_s_pasportom(tmp_path, monkeypatch, 'годен')
    p = tmp_path / 'pasport.json'
    d = json.loads(p.read_text(encoding='utf-8'))
    d['shagi'].append({'imya': 'upak', 'status': 'proshla', 'chisla': {'dovorot_grad': 9.0}, 'vyhod': {}})
    p.write_text(json.dumps(d), encoding='utf-8')
    rez = K.Rezultat('proshla', vyhod={'glb': glb})
    U._rovno(rez, tovar, None)
    assert K.sha_fayla(glb) != sha and rez.chisla['dovorot_grad'] == 9.0 and 'bez_dovorota' not in rez.chisla


def stul_s_nakloshnoj_spinkoj(grad=9.0):
    """Сиденье лежит ровно, спинка отклонена назад по конструкции (как у стула 112923:10702580113764019108: сиденье 0,04°, спинка 9°, замер «корпус 4,2°»)."""
    Vs, Fs = yashchik(0.45, 0.05, 0.45, n=8)
    Vs[:, 1] += 0.40
    Vb, Fb = yashchik(0.45, 0.45, 0.03, n=8)
    Vb = povernut(Vb, 0, grad)                       # наклон вокруг оси X: верх спинки уходит назад
    Vb[:, 2] -= 0.24
    Vb[:, 1] += 0.45
    return np.vstack([Vs, Vb]), np.vstack([Fs, Fb + len(Vs)])


def test_stul_s_naklonennoj_spinkoj_ne_krivoj():
    """Ложное «корпус наклонён»: вертикаль корпуса брала спинку, а ровное сиденье её не поддерживало → не «криво»."""
    V, Fc = stul_s_nakloshnoj_spinkoj()
    d = KR.zamer(V, Fc)
    assert d['korpus_grad'] > 3.5 and d['korpus_dolya'] >= 0.5          # старый замер видит «наклон корпуса»
    assert d['verh_grad'] <= 1.5 and d['verh_dolya'] >= 0.15            # а сиденье стоит ровно
    assert KR.stenki_naklonenny(d, KR.pravila()) and KR.prichiny(d) == []
    assert np.allclose(KR.dovorot(V, Fc), np.eye(3))                    # и не доворачивается: сиденье не кренить


def test_nakloshnnyj_korpus_s_naklonnoj_kryshkoj_po_prezhnemu_krivoj():
    """Охрана от обратной ошибки: у кривого шкафа наклонена и крышка — стенки не оправдание."""
    V, Fc = yashchik()
    d = KR.zamer(povernut(V, 2, 6.0), Fc)
    assert d['verh_grad'] > 1.5 and not KR.stenki_naklonenny(d, KR.pravila())
    assert 'корпус наклонён' in ' '.join(KR.prichiny(d))


def test_net_zamera_verha_prezhnee_povedenie():
    d = {'korpus_grad': 6.0, 'korpus_dolya': 0.9}
    assert not KR.stenki_naklonenny(d, KR.pravila()) and KR.prichiny(d) == ['корпус наклонён (6.0°)']
