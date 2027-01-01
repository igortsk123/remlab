"""Тесты zashchita_sosedej.py (Z3485, r3): синтетика на масках, без GLB и cpu-тяжёлого. Номера товаров — только здесь."""
import os
import re
import sys

import numpy as np
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import zashchita_sosedej as Z  # noqa: E402

FORMA_OK = dict(status='ok', prichina='')
SHAPE = (200, 200)


def reg(r0, r1, c0, c1):
    m = np.zeros(SHAPE, bool)
    m[r0:r1, c0:c1] = True
    return m


def pasport(*parts):
    return dict(product_id='tst', parts=[dict(part_id=p[0], pack_ids=list(p[1]), material=p[2], status=p[3] if len(p) > 3 else 'planned') for p in parts])


PAS = pasport(('d0', ['d0'], 'metal'), ('d1', ['d1'], 'chrome'), ('ostatok', [], 'velour'))
MASKS = {'d0': reg(0, 100, 0, 100), 'd1': reg(110, 113, 0, 40), '': reg(0, 200, 100, 200)}        # d1 — тонкая полоса 3×40 = 120 текселей


def izm(*regs):
    m = np.zeros(SHAPE, bool)
    for r in regs:
        m |= r
    return m


def test_semejstvo():
    assert Z.semejstvo('wood_oak') == 'wood' and Z.semejstvo('panel_ldsp') == 'wood' and Z.semejstvo('chrome') == 'metal' and Z.semejstvo('metal') == 'metal'
    assert Z.semejstvo('velour') == 'fabric' and Z.semejstvo('boucle') == 'fabric' and Z.semejstvo('mirror') == 'mirror' and Z.semejstvo('unknown') is None and Z.semejstvo(None) is None


def test_zashchishchennye_po_pasportu_etap_tkan():
    p = pasport(('d0', ['d0'], 'metal'), ('d2', ['d2'], 'velour', 'planned'), ('d3', ['d3'], 'velour', 'geometry_mismatch'), ('d4', ['d4'], 'unknown', 'unknown'),
                ('ostatok', [], 'boucle'), ('d5', ['d5'], 'wood_oak'))
    z = Z.zashchishchennye(p, 'tkan')
    assert z['d0']['zashch'] and z['d5']['zashch']                                   # металл и дерево — защищены
    assert not z['d2']['zashch'] and not z['']['zashch']                              # ткань со статусом planned и остаток — разрешены
    assert z['d3']['zashch'] and z['d4']['zashch']                                    # geometry_mismatch и unknown — защищены
    with pytest.raises(ValueError):
        Z.zashchishchennye(p, 'kraska')


def test_chuzhaya_tkan_na_metall_fail():
    z = Z.zashchishchennye(PAS, 'tkan')
    rows = Z.ocenit(izm(reg(0, 100, 0, 100)), MASKS, z)                              # ткань «легла» на металл d0 целиком
    st, pr = Z.itog(rows, FORMA_OK)
    assert st == 'FAIL' and any('d0' in x for x in pr)


def test_nanesenie_tolko_na_obivku_ne_fail_i_tonkaya_ne_ok():
    z = Z.zashchishchennye(PAS, 'tkan')
    rows = Z.ocenit(izm(MASKS['']), MASKS, z)                                         # изменена только обивка (остаток)
    by = {r['id']: r for r in rows}
    assert by['d0']['status'] == 'ok' and by['']['status'] == 'razresheno'
    assert by['d1']['status'] == 'malo_obyazat'                                       # тонкая защищаемая — не «ok»
    st, pr = Z.itog(rows, FORMA_OK)
    assert st == 'UNKNOWN' and any('d1' in x and 'не оценена' in x for x in pr)


def test_vse_zashchishchennye_otsenyeny_i_chisty_ok():
    p = pasport(('d0', ['d0'], 'metal'), ('ostatok', [], 'velour'))
    z = Z.zashchishchennye(p, 'tkan')
    rows = Z.ocenit(izm(MASKS['']), {'d0': MASKS['d0'], '': MASKS['']}, z)
    assert Z.itog(rows, FORMA_OK)[0] == 'OK'


def test_pustoe_perekodirovanie_ne_fail():
    """«Стало» = то же Было, пропущенное через сжатие: изменено 3 % текселей металла — столько же шума в контроле → не FAIL, итог OK"""
    p = pasport(('d0', ['d0'], 'metal'), ('ostatok', [], 'velour'))
    z = Z.zashchishchennye(p, 'tkan')
    rng = np.random.RandomState(0)
    shum = rng.rand(*SHAPE) < 0.03
    masks = {'d0': MASKS['d0'], '': MASKS['']}
    rows = Z.ocenit(shum, masks, z, izm_kontrol=shum)
    assert {r['id']: r for r in rows}['d0']['izm_chistaya'] == 0.0
    assert Z.itog(rows, FORMA_OK)[0] == 'OK'
    rows2 = Z.ocenit(shum, masks, z)                                                  # без контроля тот же шум 3 % > 1 % → FAIL (строже)
    assert Z.itog(rows2, FORMA_OK)[0] == 'FAIL'


def test_tonkaya_izmenena_fail_a_ne_malo():
    z = Z.zashchishchennye(PAS, 'tkan')
    rows = Z.ocenit(izm(MASKS['d1']), MASKS, z)                                       # ножка-полоса 120 текселей изменена целиком
    assert {r['id']: r for r in rows}['d1']['status'] == 'FAIL'
    assert Z.itog(rows, FORMA_OK)[0] == 'FAIL'


def test_stik_s_razreshennoj_ne_schitaetsya_i_vyvoditsya():
    """защищаемая деталь частью текселей общая с обивкой: изменение в общей части (там ткань положена по праву) не даёт FAIL"""
    p = pasport(('d0', ['d0'], 'metal'), ('ostatok', [], 'velour'))
    z = Z.zashchishchennye(p, 'tkan')
    d0 = reg(0, 100, 50, 150)                                                         # d0 заходит в зону обивки (cols 100..150)
    obiv = reg(0, 200, 100, 200)
    rows = Z.ocenit(izm(obiv), {'d0': d0, '': obiv}, z)
    r0 = {r['id']: r for r in rows}['d0']
    assert r0['status'] == 'ok' and r0['stik_tekselej'] == 5000
    assert r0['kajma_tekselej'] == 200 and r0['tekselej'] == 4800           # 2 px вдоль шва (100 строк × 2) — кайма, не оценивается (Z4308)


def test_obshchij_uv_ne_ok():
    """S05: у защищаемой детали большая часть текселей общая с обивкой — изменение не отличить от законного → UNKNOWN, не ok"""
    p = pasport(('d0', ['d0'], 'metal'), ('ostatok', [], 'velour'))
    d0 = reg(0, 100, 0, 300 // 2)            # 100×150 = 15000 текселей
    obiv = reg(0, 100, 50, 200)              # общие с d0: cols 50..150 = 10000 из 15000
    masks = {'d0': d0, '': obiv}
    rows = Z.ocenit(izm(obiv), masks, Z.zashchishchennye(p, 'tkan'))
    r0 = {r['id']: r for r in rows}['d0']
    assert r0['status'] == 'obshchij_uv' and r0['stik_tekselej'] == 10000
    st, pr = Z.itog(rows, FORMA_OK)
    assert st == 'UNKNOWN' and any('общий UV' in x for x in pr)


def test_net_zashchishchaemyh_ne_ok():
    p = pasport(('ostatok', [], 'velour'))
    rows = Z.ocenit(izm(MASKS['']), {'': MASKS['']}, Z.zashchishchennye(p, 'tkan'))
    st, pr = Z.itog(rows, FORMA_OK)
    assert st == 'UNKNOWN' and any('нет ни одной' in x for x in pr)


def test_net_maski_zashchishchaemoj_unknown():
    p = pasport(('d0', ['d0'], 'metal'), ('d9', ['d9'], 'metal'), ('ostatok', [], 'velour'))
    rows = Z.ocenit(izm(MASKS['']), {'d0': MASKS['d0'], '': MASKS['']}, Z.zashchishchennye(p, 'tkan'))
    assert {r['id']: r for r in rows}['d9']['status'] == 'netu_maski'
    assert Z.itog(rows, FORMA_OK)[0] == 'UNKNOWN'


def test_deталь_s_unknown_materialom_zashchishchena():
    p = pasport(('d0', ['d0'], 'unknown', 'unknown'), ('ostatok', [], 'velour'))
    rows = Z.ocenit(izm(MASKS['d0']), {'d0': MASKS['d0'], '': MASKS['']}, Z.zashchishchennye(p, 'tkan'))
    assert Z.itog(rows, FORMA_OK)[0] == 'FAIL'


def test_forma_fail_unknown_i_ne_sverena():
    p = pasport(('d0', ['d0'], 'metal'), ('ostatok', [], 'velour'))
    rows = Z.ocenit(izm(MASKS['']), {'d0': MASKS['d0'], '': MASKS['']}, Z.zashchishchennye(p, 'tkan'))
    assert Z.itog(rows, dict(status='FAIL', prichina='хеш изменился'))[0] == 'FAIL'
    assert Z.itog(rows, dict(status='UNKNOWN', prichina='gltfpack не нашёл'))[0] == 'UNKNOWN'
    assert Z.itog(rows, None)[0] == 'UNKNOWN'


def test_etap_derevo_zashchishchaet_tkan_i_metall():
    p = pasport(('d0', ['d0'], 'metal'), ('d2', ['d2'], 'wood_oak'), ('ostatok', [], 'velour'))
    z = Z.zashchishchennye(p, 'derevo')
    assert z['d0']['zashch'] and not z['d2']['zashch'] and z['']['zashch']


def test_bez_nomerov_tovarov_v_kode():
    src = open(os.path.join(HERE, 'zashchita_sosedej.py'), encoding='utf-8').read()
    src = re.sub(r'""".*?"""', '', src, flags=re.S)
    assert not re.search(r"['\"]n\d{1,2}['\"]", src)


def test_neskolko_etapov_cherez_zapyatuyu():
    p = dict(product_id='t', parts=[dict(part_id='d0', pack_ids=['d0'], material='metal', status='planned'),
                                    dict(part_id='d2', pack_ids=['d2'], material='wood_oak', status='planned'),
                                    dict(part_id='d3', pack_ids=['d3'], material='unknown', status='unknown'),
                                    dict(part_id='ostatok', pack_ids=[], material='velour', status='planned')])
    z = Z.zashchishchennye(p, 'tkan,derevo')
    assert z['d0']['zashch'] and z['d3']['zashch']
    assert not z['d2']['zashch'] and not z['']['zashch']


# ───────────────── возврат приёмки p20 (01.01): дыра «деталь вне паспорта», общий pack_id, интерфейс интегратора ─────────────────
import hashlib  # noqa: E402
import itertools  # noqa: E402
import json  # noqa: E402


def test_klyuch_maski_vne_pasporta_zashchishchen_izmenenie_fail():
    """проба p20: деталь модели без записи в паспорте изменена целиком → раньше «OK»; теперь FAIL"""
    masks = dict(MASKS, d9=reg(150, 200, 0, 60))                     # d9 нет в PAS
    rows = Z.ocenit(izm(reg(150, 200, 0, 60)), masks, Z.zashchishchennye(PAS, 'tkan'))
    r9 = next(r for r in rows if r['id'] == 'd9')
    assert r9['status'] == 'FAIL' and r9['zashch'] and r9['v_pasporte'] is False
    st, pr = Z.itog(rows, FORMA_OK)
    assert st == 'FAIL' and any('нет в паспорте' in p for p in pr)


def test_klyuch_maski_vne_pasporta_bez_izmenenij_ne_portit_itog():
    pas = pasport(('d0', ['d0'], 'metal'), ('ostatok', [], 'velour'))
    masks = {'d0': reg(0, 100, 0, 100), 'd9': reg(150, 200, 0, 60), '': reg(0, 200, 100, 200)}
    rows = Z.ocenit(izm(masks['']), masks, Z.zashchishchennye(pas, 'tkan'))      # изменена только разрешённая обивка (остаток пака)
    assert next(r for r in rows if r['id'] == 'd9')['status'] == 'ok'
    assert Z.itog(rows, FORMA_OK)[0] == 'OK'


def test_tonkaya_deta_vne_pasporta_izmenena_fail():
    masks = dict(MASKS, d9=reg(190, 193, 0, 40))                      # 120 текселей < MIN_TEKSELEJ
    rows = Z.ocenit(izm(masks['d9']), masks, Z.zashchishchennye(PAS, 'tkan'))
    assert next(r for r in rows if r['id'] == 'd9')['status'] == 'FAIL'


def test_pustoj_klyuch_vne_pasporta_tozhe_zashchishchen():
    """паспорт без записи об остатке пака: ключ '' (грани без детали) — не «свободная зона»"""
    pas = pasport(('d0', ['d0'], 'metal'), ('d1', ['d1'], 'velour'))
    masks = {'d0': reg(0, 100, 0, 100), 'd1': reg(110, 190, 0, 100), '': reg(0, 200, 150, 200)}
    rows = Z.ocenit(izm(masks['']), masks, Z.zashchishchennye(pas, 'tkan'))
    assert next(r for r in rows if r['id'] == '')['status'] == 'FAIL'


def _obshchij(perm):
    """ткань и хром на ОДНОМ ключе d0 (общий pack_id), плюс металл на d1; порядок деталей — по перестановке"""
    base = [('t', ['d0'], 'velour'), ('c', ['d0'], 'chrome'), ('m', ['d1'], 'metal')]
    return pasport(*[base[i] for i in perm])


def test_obshchij_pack_id_tkan_i_hrom_ne_zavisit_ot_poryadka():
    res = set()
    for perm in itertools.permutations(range(3)):
        z = Z.zashchishchennye(_obshchij(perm), 'tkan')
        res.add(json.dumps(z, sort_keys=True))
        assert z['d0']['zashch'] is True and z['d0']['material'] == 'chrome' and z['d0']['obshchij'] is True     # хром старше ткани
    assert len(res) == 1


def test_obshchij_pack_id_etap_metall_razreshaet_hrom_v_lyubom_poryadke():
    for perm in itertools.permutations(range(3)):
        z = Z.zashchishchennye(_obshchij(perm), 'metall')
        assert z['d0']['zashch'] is False and z['d0']['material'] == 'chrome'


def test_prioritet_zerkalo_steklo_hrom_chernyj_metall_metall_prochee_tkan():
    mats = ['velour', 'wood_oak', 'metal', 'black_metal', 'chrome', 'glass', 'mirror']
    ocherednost = ['mirror', 'glass', 'chrome', 'black_metal', 'metal', 'wood_oak', 'velour']
    for pervyj, vtoroj in zip(ocherednost, ocherednost[1:]):
        for par in ([pervyj, vtoroj], [vtoroj, pervyj]):
            pas = pasport(*[('p%d' % i, ['k'], m) for i, m in enumerate(par)])
            assert Z.zashchishchennye(pas, 'tkan')['k']['material'] == pervyj, par
    assert set(mats) == set(ocherednost)


def test_obshchij_klyuch_tkan_s_unknown_zashchishchen():
    """ткань + деталь с неизвестным материалом на одном ключе: защищена (unknown старше ткани), в любом порядке"""
    for par in ([('a', ['k'], 'velour'), ('b', ['k'], 'unknown', 'unknown')], [('b', ['k'], 'unknown', 'unknown'), ('a', ['k'], 'velour')]):
        assert Z.zashchishchennye(pasport(*par), 'tkan')['k']['zashch'] is True


# ── интерфейс по контракту интегратора: --pid --in --pasport --out --attempt (+ --etap/--stage) ──
def _fajly(tmp_path, soderzhimoe=b'glb-stalo'):
    vh = tmp_path / 'vhod.glb'
    vh.write_bytes(soderzhimoe)
    bylo = tmp_path / 'bylo.glb'
    bylo.write_bytes(b'glb-bylo')
    pas = tmp_path / 'tst.parts.json'
    pas.write_text(json.dumps(PAS))
    return vh, bylo, pas


def _stage(out):
    return json.loads((out / 'stage.json').read_text(encoding='utf-8'))


def test_kontrakt_input_sha256_eto_fajl_in_a_ne_bylo(tmp_path, monkeypatch):
    vh, bylo, pas = _fajly(tmp_path)
    monkeypatch.setattr(Z, 'proverit_paru', lambda *a, **k: dict(status='OK', prichiny=[], rows=[], forma=FORMA_OK, izmereniya={}))
    out = tmp_path / 'out'
    rc = Z.main(['--pid', 'n1', '--in', str(vh), '--bylo', str(bylo), '--pasport', str(pas), '--out', str(out), '--attempt', '2', '--etap', 'tkan'])
    s = _stage(out)
    assert rc == 0 and s['status'] == 'OK' and s['stage'] == 'zashchita_sosedej' and s['product_id'] == 'n1'
    assert s['input_sha256'] == hashlib.sha256(b'glb-stalo').hexdigest()          # хеш --in; интегратор сверяет именно его
    assert s['input_sha256'] != hashlib.sha256(b'glb-bylo').hexdigest()
    assert s['output_glb'] == str(vh) and s['output_sha256'] == s['input_sha256']   # проверочный шаг файл не выпускает
    assert s['izmereniya']['attempt'] == 2


def test_kontrakt_kod_vozvrata_0_pri_fail_i_unknown(tmp_path, monkeypatch):
    vh, bylo, pas = _fajly(tmp_path)
    for st in ('FAIL', 'UNKNOWN'):
        monkeypatch.setattr(Z, 'proverit_paru', lambda *a, _st=st, **k: dict(status=_st, prichiny=['x'], rows=[], forma=FORMA_OK, izmereniya={}))
        out = tmp_path / ('o' + st)
        assert Z.main(['--pid', 'n1', '--in', str(vh), '--bylo', str(bylo), '--pasport', str(pas), '--out', str(out), '--etap', 'tkan']) == 0
        assert _stage(out)['status'] == st            # не 0 интегратор считает «ОШИБКОЙ» и повторяет зря


def test_bez_etapa_unknown_s_prichinoj(tmp_path, monkeypatch):
    vh, bylo, pas = _fajly(tmp_path)
    monkeypatch.setattr(Z, 'proverit_paru', lambda *a, **k: pytest.fail('без этапа проверка не должна идти'))
    out = tmp_path / 'out'
    assert Z.main(['--pid', 'n1', '--in', str(vh), '--bylo', str(bylo), '--pasport', str(pas), '--out', str(out)]) == 0
    s = _stage(out)
    assert s['status'] == 'UNKNOWN' and 'этап не задан' in s['prichina']
    assert s['input_sha256'] == hashlib.sha256(b'glb-stalo').hexdigest()


def test_stage_kak_etap(tmp_path, monkeypatch):
    vh, bylo, pas = _fajly(tmp_path)
    poluchen = {}
    monkeypatch.setattr(Z, 'proverit_paru', lambda W, nid, b, s, p, etap, kontrol=True: poluchen.update(etap=etap) or dict(status='OK', prichiny=[], rows=[], forma=FORMA_OK, izmereniya={}))
    Z.main(['--pid', 'n1', '--in', str(vh), '--bylo', str(bylo), '--pasport', str(pas), '--out', str(tmp_path / 'o'), '--stage', 'derevo'])
    assert poluchen['etap'] == 'derevo'


def test_net_faila_in_unknown(tmp_path):
    out = tmp_path / 'out'
    assert Z.main(['--pid', 'n1', '--in', str(tmp_path / 'net.glb'), '--bylo', str(tmp_path / 'b.glb'), '--pasport', str(tmp_path / 'p.json'), '--out', str(out), '--etap', 'tkan']) == 0
    s = _stage(out)
    assert s['status'] == 'UNKNOWN' and s['input_sha256'] is None and 'нет файла --in' in s['prichina']


def test_oshibka_argumentov_kod_2(tmp_path):
    assert Z.main(['--pid', 'n1']) == 2


MANIFEST_ZAG = 'n\tna_stranice\tbaza_bajt\tposlednyaya\n'


def _manifest(tmp_path, stroki, kol='последняя_допустимая_версия_(источник:байт:sha16:путь)'):
    p = tmp_path / 'manifest.tsv'
    p.write_text('n\tbaza_bajt\t%s\n' % kol + ''.join('%s\t1\t%s\n' % s for s in stroki), encoding='utf-8')
    return str(p)


def test_bylo_iz_manifesta(tmp_path):
    m = _manifest(tmp_path, [('1', 'src:10:abcdef0123456789:/tmp/a.glb'), ('16', 'p21:20:0123456789abcdef:/tmp/dir:s/b.glb'), ('3', '-')])
    assert Z.bylo_iz_manifesta(m, 'n01') == ('/tmp/a.glb', 'abcdef0123456789', None)
    assert Z.bylo_iz_manifesta(m, 'n16') == ('/tmp/dir:s/b.glb', '0123456789abcdef', None)      # двоеточие в пути не ломает разбор
    assert Z.bylo_iz_manifesta(m, 'n3')[0] is None and 'нет последней допустимой' in Z.bylo_iz_manifesta(m, 'n3')[2]
    assert Z.bylo_iz_manifesta(m, 'n99')[2] == 'товара нет в манифесте'
    assert Z.bylo_iz_manifesta(str(tmp_path / 'net.tsv'), 'n1')[0] is None
    assert Z.bylo_iz_manifesta(_manifest(tmp_path, [], kol='drugaya'), 'n1')[0] is None


def test_bylo_iz_manifesta_sha16_ne_sovpal_unknown(tmp_path, monkeypatch):
    vh, bylo, pas = _fajly(tmp_path)
    m = _manifest(tmp_path, [('1', 'src:10:0000000000000000:%s' % bylo)])
    monkeypatch.setattr(Z, 'proverit_paru', lambda *a, **k: pytest.fail('файл не тот — проверка не идёт'))
    out = tmp_path / 'out'
    Z.main(['--pid', 'n1', '--in', str(vh), '--manifest', m, '--pasport', str(pas), '--out', str(out), '--etap', 'tkan'])
    assert _stage(out)['status'] == 'UNKNOWN' and 'не совпало по sha16' in _stage(out)['prichina']


def test_bylo_iz_manifesta_sovpal_idet_v_proverku(tmp_path, monkeypatch):
    vh, bylo, pas = _fajly(tmp_path)
    sha16 = hashlib.sha256(b'glb-bylo').hexdigest()[:16]
    m = _manifest(tmp_path, [('1', 'src:8:%s:%s' % (sha16, bylo))])
    poluchen = {}
    monkeypatch.setattr(Z, 'proverit_paru', lambda W, nid, b, s, p, etap, kontrol=True: poluchen.update(bylo=b, stalo=s) or dict(status='OK', prichiny=[], rows=[], forma=FORMA_OK, izmereniya={}))
    Z.main(['--pid', 'n1', '--in', str(vh), '--manifest', m, '--pasport', str(pas), '--out', str(tmp_path / 'o'), '--etap', 'tkan'])
    assert poluchen == dict(bylo=str(bylo), stalo=str(vh))
