"""Защиты А3 ночи 13.12: нет ключа шлюза — отказ до старта, своя причина и ❗ в schet.txt (п.12)."""
import pytest

from tools.scout.konveyer import kontrakt as K
from tools.scout.konveyer import run as R
from tools.scout.konveyer import stranica as S
from tools.scout.konveyer import stranica_konvejerov as P


@pytest.fixture
def pustili(monkeypatch):
    vidno = []
    monkeypatch.setattr(R, 'vypolnit', lambda nomera, k, cfg: vidno.append(k) or {'tovarov': 1, 'itogi': {}, 'potracheno': 0.0})
    return vidno


def _argv(tmp_path, *klyuchi):
    (tmp_path / 'spisok.txt').write_text('112923:40000000000000000001\n')
    return ['--spisok', str(tmp_path / 'spisok.txt'), '--papka', str(tmp_path / 'p'), *klyuchi]


@pytest.mark.parametrize('shagi', ['shagi.json', 'shagi-k2.json'])
def test_bez_klyucha_pachka_ne_nachinaetsya(tmp_path, capsys, monkeypatch, pustili, shagi):
    import os
    monkeypatch.setattr(R, 'klyuch_shlyuza_est', lambda: False)
    cfg = os.path.join(os.path.dirname(R.__file__), shagi)
    assert R.main(_argv(tmp_path, '--suho', '--shagi', cfg)) == 2 and not pustili
    assert K.NET_KLYUCHA in capsys.readouterr().err and not (tmp_path / 'p').exists()
    monkeypatch.setattr(R, 'klyuch_shlyuza_est', lambda: True)
    assert R.main(_argv(tmp_path, '--suho', '--shagi', cfg)) == 0


def test_bez_gltfpack_pachka_ne_nachinaetsya(tmp_path, capsys, monkeypatch, pustili):
    """Нет программы — сбой машины: отказ до первого шага, а не «на глаз» у всех товаров (советник 14.12)."""
    import os
    import sys
    sys.path.insert(0, os.path.join(os.path.dirname(R.__file__), '..'))
    import mesh_rovno_razmer as RR
    monkeypatch.setattr(R, 'klyuch_shlyuza_est', lambda: True)
    monkeypatch.setattr(RR, 'GLTFPACK', str(tmp_path / 'net-takoj-gltfpack'))
    cfg = os.path.join(os.path.dirname(R.__file__), 'shagi.json')
    assert R.main(_argv(tmp_path, '--suho', '--shagi', cfg)) == 2 and not pustili
    assert 'нет программы gltfpack' in capsys.readouterr().err and not (tmp_path / 'p').exists()
    monkeypatch.setattr(RR, 'GLTFPACK', sys.executable)                  # любой запускаемый файл: проверка только о наличии
    assert R.main(_argv(tmp_path, '--suho', '--shagi', cfg)) == 0


def test_net_klyucha_svoya_prichina_i_vosklicanie():
    shagi = {'pered_vlm': [{'prichina': 'нейросеть недоступна: SystemExit: нет VERCEL_AI_GATEWAY_KEY — см. …'}]}
    rez = K.ne_provereno('глазом: перёд спорный')
    K.otmetit_net_klyucha(rez, shagi)
    assert rez.prichina == f'{K.NET_KLYUCHA}: глазом: перёд спорный'
    drugaya = K.ne_provereno('глазом: перёд спорный')
    K.otmetit_net_klyucha(drugaya, {'pered_vlm': [{'prichina': 'дневной лимит расходов на нейросеть'}]})
    assert drugaya.prichina == 'глазом: перёд спорный'

    brak = K.Rezultat(status='ne_proshla', prichina='дыра в форме', vyhod={}, chisla={'polosa': 'brak'}, vremya_s=0)
    K.otmetit_net_klyucha(brak, shagi)
    assert brak.prichina == 'дыра в форме'
    assert not K.net_klyucha({'status': 'ne_proshla', 'chisla': {'polosa': 'brak', 'postanovka': {'shagi': shagi}}})

    novyj = {'imya': 'forma', 'status': 'ne_provereno', 'prichina': rez.prichina, 'chisla': {}}
    staryj = {'imya': 'forma', 'status': 'ne_provereno', 'prichina': 'глазом: перёд спорный', 'chisla': {'postanovka': {'shagi': shagi}}}
    for z in (novyj, staryj):
        d = {'shagi': [z], 'itog': {'status': 'ne_provereno'}, 'popytki': []}
        assert S.razobrat(d) == ('forma_glaz', 'Форму проверить не смогли: нет ключа шлюза.')
    n = ['112923:4000000000000000000%d' % i for i in (1, 2)]
    v = {'sha': 'x', 'vid': '?', 'src': '/p/m.glb', 'odobrena': False, 'kogda': 1.0, 'pochemu': '', 'iz_pasporta': True}
    tovary = {nn: {'versii': {'x': dict(v)}, 'pasport': {'shagi': [z]}} for nn, z in zip(n, (novyj, staryj))}
    s = P.schet_spiska(n, tovary)
    assert f'❗ {K.NET_KLYUCHA}: форма не проверена у 2' in P.stroka_scheta('k3', s, 2)


def test_oba_shaga_formy_prosyat_klyuch_i_pomechayut():
    import inspect

    from tools.scout.konveyer import shag_forma, shag_forma_post
    for m in (shag_forma, shag_forma_post):
        assert m.nuzhen_klyuch() is True                     # rules/forma-postanovka.json: vlm_pered
        assert 'K.otmetit_net_klyucha(rez' in inspect.getsource(m.run), m.__name__


def test_proba_ne_pishet_v_boevye_papki(tmp_path, capsys, monkeypatch, pustili):
    boevye = tmp_path / 'konveyer-75'
    (boevye / 'k3f').mkdir(parents=True)
    monkeypatch.setattr(R, 'BOEVYE', str(boevye))
    argv = _argv(tmp_path)
    argv[argv.index('--papka') + 1] = str(boevye / 'k3f')
    assert R.main([*argv, '--potolok', '0.6']) == 2 and not pustili
    assert 'проба не пишет в боевые папки' in capsys.readouterr().err
    assert not list((boevye / 'k3f').iterdir())                                  # отказ до первой записи
    (tmp_path / 'ssylka').symlink_to(boevye / 'k3f')                            # ссылка на боевую папку — тоже боевая
    assert R.proba_v_boevuyu(str(tmp_path / 'ssylka'), 0.6, {})
    assert R.proba_v_boevuyu(str(boevye / 'k5-proba'), None, {'proba': True})
    assert not R.proba_v_boevuyu(str(boevye / 'k3f'), None, {})                    # обычная пачка — без предела
    assert not R.proba_v_boevuyu(str(boevye / 'k3f'), 0.0, {})                     # платить нечем — доделка бесплатных шагов
    assert not R.proba_v_boevuyu(str(tmp_path / 'kopiya'), 0.6, {})                 # проба на копии
    assert not R.proba_v_boevuyu(str(tmp_path / 'konveyer-75-proba'), 0.6, {})      # похожее имя рядом — не боевая
