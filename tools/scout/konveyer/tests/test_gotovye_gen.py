"""Z102: готовая модель соседнего прогона годится только при совпадении паспорта (образ, ветка, gen_worker_env); проба ничего не подставляет.
Случай 24.12 (проба Марти-2, варианты 50 и off): имя файла совпало, окружение воркера другое — модель варианта 20 уходила без машины."""
import inspect
import json
import os

from tools.scout.konveyer import gotovye_gen as GG
from tools.scout.konveyer import shag_gen as G
from tools.scout.konveyer import shag_gen_k6 as K6

N1, N2 = '112923:111', '112923:222'
K1 = '112923_111'
ENV_K6 = dict(K6.NASTROJKI['gen_worker_env'])
OBRAZ = K6.NASTROJKI['gen_image']


def _glb(p, bajt=1_200_000):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, 'wb') as f:
        f.write(b'glTF' + b'\0' * (bajt - 4))


def _sosed(tmp, k=K1, gen=None, popytki=None, out='out-x', pasport=True, bajt=1_200_000):
    """paket/progon-a: gen-paket/<out>/<k>-1024-42-0-tex.glb и паспорт <k>/pasport.json (gen по умолчанию — к6 с env)."""
    prog = tmp / 'paket' / 'progon-a'
    glb = prog / 'gen-paket' / out / f'{k}-1024-42-0-tex.glb'
    _glb(str(glb), bajt)
    if pasport:
        g = {'vesa': OBRAZ, 'vetka': 'pixal3d-tex/k6', 'seed': 42, 'istochnik': str(glb), 'env': dict(ENV_K6)}
        g.update(gen or {})
        g = {a: b for a, b in g.items() if b is not None}
        (prog / k).mkdir(parents=True, exist_ok=True)
        (prog / k / 'pasport.json').write_text(json.dumps({'gen': g, 'popytki': popytki if popytki is not None else ['odno: платный заход']}), encoding='utf-8')
    return prog / 'gen-paket' / out


def _argv(tmp, dop=None, potolok=None):
    pak = tmp / 'paket'
    pak.mkdir(parents=True, exist_ok=True)
    (pak / 'sp.txt').write_text(f'{N1}\n{N2}\n')
    (pak / 'dop.json').write_text(json.dumps({'ploshchadka': 'salad', **(dop or {})}))
    argv = ['--spisok', str(pak / 'sp.txt'), '--papka', str(pak / 'progon-novyj'), '--shagi', 's.json', '--dop', str(pak / 'dop.json')]
    return argv + (['--potolok', str(potolok)] if potolok is not None else [])


def _gotovye(argv):
    return json.load(open(argv[argv.index('--dop') + 1])).get('gen_gotovye')


def _zapusk(tmp, dop=None, potolok=None, **kw):
    argv = _argv(tmp, dop, potolok)
    log = []
    return argv, GG.primenit(argv, log.append, **kw), log


def test_tot_zhe_zakaz_beretsya_i_gotovoe_idet_bez_mashiny(tmp_path):
    out = _sosed(tmp_path)
    argv, res, log = _zapusk(tmp_path)
    assert res != argv and _gotovye(res) == [str(out)]
    assert any(N1 in s and 'пропуск оплаты gen' in s and 'деньги 0.00' in s for s in log)
    assert not any(N2 in s for s in log)                          # непосчитанный идёт в gen как раньше


def test_marti2_varianty_50_i_off_ne_berut_model_varianta_20(tmp_path):
    _sosed(tmp_path)                                                # сосед посчитан с окружением к6 (вариант 20)
    for prochee in ({'PIXTEX_VARIANT': '50'}, {'PIXTEX_VARIANT': 'off'}):
        argv, res, log = _zapusk(tmp_path, {'gen_worker_env': {**ENV_K6, **prochee}})
        assert res == argv, prochee                                # argv не тронут: gen пойдёт на машину
        assert any('другое окружение воркера' in s and N1 in s for s in log), log


def test_pasport_bez_env_stariy_progon_beretsya_tolko_pri_standartnom_env(tmp_path):
    _sosed(tmp_path, gen={'env': None})                            # паспорт 23.12: env в нём не писался
    argv, res, _ = _zapusk(tmp_path)
    assert res != argv                                             # стандарт к6 (int8) — те же настройки
    argv, res, log = _zapusk(tmp_path, {'gen_worker_env': {**ENV_K6, 'PIXTEX_VARIANT': '50'}})
    assert res == argv and any('нестандартное' in s for s in log)
    argv, res, log = _zapusk(tmp_path, {'gen_worker_env': {**ENV_K6, 'PIXTEX_COMFY_QUANT': 'fp16'}})
    assert res == argv


def test_drugoj_obraz_i_drugaya_vetka_ne_berutsya(tmp_path):
    _sosed(tmp_path)
    argv, res, log = _zapusk(tmp_path, {'gen_image': 'obraz-B@sha256:' + '2' * 64})
    assert res == argv and any('другой образ' in s for s in log)
    argv, res, log = _zapusk(tmp_path, {'gen_worker_env': {**ENV_K6, 'PIXTEX_SHAPE_FROM': 'k6t'}})
    assert res == argv and any('другая ветка' in s for s in log)


def test_net_pasporta_ili_gen_ne_beryom(tmp_path):
    _sosed(tmp_path, pasport=False)
    argv, res, log = _zapusk(tmp_path)
    assert res == argv and any('нет паспорта' in s for s in log)


def test_model_vzyataya_u_drugogo_ne_svidetelstvo(tmp_path):
    _sosed(tmp_path, popytki=['odno: взято уже посчитанное'])      # паспорт записал настройки ЗАБРАВШЕГО, а не тех, кто считал
    argv, res, log = _zapusk(tmp_path)
    assert res == argv and any('чужой заказ' in s for s in log)


def test_pasport_ukazyvaet_na_drugoj_fajl(tmp_path):
    _sosed(tmp_path, gen={'istochnik': str(tmp_path / 'gde-to-eshchyo' / 'x.glb')})
    argv, res, log = _zapusk(tmp_path)
    assert res == argv and any('другой файл' in s for s in log)


def test_proba_nichego_ne_podstavlyaet(tmp_path):
    _sosed(tmp_path)
    argv, res, log = _zapusk(tmp_path, {'proba': True})
    assert res == argv and not log
    argv, res, log = _zapusk(tmp_path, potolok=1.5)
    assert res == argv and any('проба' in s for s in log)
    assert G.gotovyj_glb(N1, {'proba': True, 'gen_gotovye': [str(_sosed(tmp_path))]}) is None     # и явный gen_gotovye в пробе не берётся
    assert G.gotovyj_glb(N1, {'gen_gotovye': [str(_sosed(tmp_path))]}) is not None                # без пробы — берётся, как раньше


def test_obrezok_chuzhoj_paket_gen_vid_i_bez_zashchity(tmp_path):
    _sosed(tmp_path, bajt=5000)
    argv, res, _ = _zapusk(tmp_path)
    assert res == argv                                             # обрезок < 1 МБ
    _sosed(tmp_path, out='out-y')
    argv, res, _ = _zapusk(tmp_path, {'gen_vid': 'c'})
    assert res == argv
    argv, res, _ = _zapusk(tmp_path, {'gen_bez_zashchity': True})
    assert res == argv
    argv = _argv(tmp_path)
    argv[argv.index('--papka') + 1] = str(tmp_path / 'drugoj-paket' / 'progon-novyj')
    assert GG.primenit(argv, lambda s: None) == argv


def test_osnova_zadayotsya_i_dop_glavnee(tmp_path):
    ef = GG.deistvuyushchij({'gen_worker_env': {'A': '1'}}, {'gen_worker_env': {'B': '2'}, 'gen_image': 'x'})
    assert ef['gen_worker_env'] == {'A': '1'} and ef['gen_image'] == 'x'      # dop заменяет ключ целиком, как у шага
    assert GG.deistvuyushchij({})['gen_worker_env'] == ENV_K6


def test_platnyj_pasport_gen_pishet_env():
    assert "'env': dict(dop.get('gen_worker_env') or {})" in inspect.getsource(G)       # без env в паспорте сосед не отличит окружение
