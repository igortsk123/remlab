"""Сторож «пачка стоит»: драйвер убит при непустой очереди → тревога; конец пачки (итог) → не тревога; без автоперезапуска. Ни сети, ни денег."""
import json
import os

from tools.scout.konveyer import storozh_pachki as S

NOMER = '112923:8965753390422189812'


def _papka(tmp_path, gen_proshla=False, svodka=False):
    p = tmp_path / 'progon'
    (p / '112923_8965753390422189812').mkdir(parents=True)
    if gen_proshla:
        (p / '112923_8965753390422189812' / 'pasport.json').write_text(json.dumps({'shagi': [{'imya': 'gen', 'status': 'proshla'}]}))
    if svodka:
        (p / 'svodka.json').write_text('{}')
    return str(p)


def _zamer(papka, t, tmp_path, zhivoj=False, soobscheniya=None):
    return S.proverit(papka, [NOMER], seychas=t, zhivoj=lambda p: zhivoj, soobschit=lambda s: (soobscheniya.append(s) or '') if soobscheniya is not None else '',
                      papka_trevog=str(tmp_path / 'trevogi'))


def test_drajver_ubit_pri_nepustoj_ocheredi_cherez_10_min_trevoga(tmp_path):
    p, msg = _papka(tmp_path), []
    assert _zamer(p, 1000.0, tmp_path, soobscheniya=msg) == 'zhdem'            # первый замер без драйвера — только отсчёт
    assert _zamer(p, 1000.0 + 599, tmp_path, soobscheniya=msg) == 'zhdem'      # ещё нет 10 минут
    assert _zamer(p, 1000.0 + 601, tmp_path, soobscheniya=msg) == 'trevoga'
    assert len(msg) == 1 and 'пачка стоит' in msg[0] and 'Автоперезапуска нет' in msg[0]
    assert 'пачка стоит' in open(os.path.join(p, S.ZHURNAL), encoding='utf-8').read()
    assert 'пачка стоит' in (tmp_path / 'trevogi' / 'pachka-stoit-progon.txt').read_text(encoding='utf-8')
    assert _zamer(p, 1000.0 + 700, tmp_path, soobscheniya=msg) == 'trevoga-uzhe' and len(msg) == 1      # одна тревога на простой


def test_pachka_doshla_do_konca_svodka_est_ne_trevoga_a_itog(tmp_path):
    p, msg = _papka(tmp_path, svodka=True), []
    assert _zamer(p, 1000.0, tmp_path, soobscheniya=msg) == 'itog'
    assert _zamer(p, 1000.0 + 3600, tmp_path, soobscheniya=msg) == 'itog'
    assert msg == [] and not (tmp_path / 'trevogi').exists()


def test_potolok_dengi_v_uslovii_net_pachka_s_itogom_posle_potolka_ne_trevoga(tmp_path):
    """Прогон дошёл до потолка/конца сам и записал svodka.json — сторож молчит; потолок денег отдельным условием не проверяется (TG 4636)."""
    import inspect
    assert 'potolok' not in inspect.getsource(S.proverit).lower()
    p = _papka(tmp_path, svodka=True)
    assert _zamer(p, 5000.0, tmp_path) == 'itog'


def test_drajver_vernulsya_do_10_min_otschet_sbroshen(tmp_path):
    p, msg = _papka(tmp_path), []
    assert _zamer(p, 1000.0, tmp_path, soobscheniya=msg) == 'zhdem'
    assert _zamer(p, 1300.0, tmp_path, zhivoj=True, soobscheniya=msg) == 'rabotaet'
    assert _zamer(p, 1900.0, tmp_path, soobscheniya=msg) == 'zhdem'            # снова отсчёт с нуля, не 15 мин
    assert msg == []


def test_ochered_pusta_gen_proshla_ne_trevoga(tmp_path):
    p, msg = _papka(tmp_path, gen_proshla=True), []
    assert _zamer(p, 1000.0, tmp_path, soobscheniya=msg) == 'pusto'
    assert _zamer(p, 1000.0 + 3600, tmp_path, soobscheniya=msg) == 'pusto' and msg == []


def test_bez_avtoperezapuska_modul_nichego_ne_zapuskaet():
    import inspect
    src = inspect.getsource(S)
    assert 'subprocess' not in src and 'os.system' not in src and 'Popen' not in src


def test_papki_net_pachka_ne_nachata_ne_trevoga(tmp_path):
    assert S.proverit(str(tmp_path / 'net-takoj'), [NOMER], seychas=1.0, zhivoj=lambda p: False) == 'ne-nachata'
