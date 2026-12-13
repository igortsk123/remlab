"""Переходник Clore → паспорта (`clore_v_pasporta`): штатный шаг gen к4 принимает готовые файлы пачки как ответ драйвера — без сети, Salad, Clore и денег.
  • товары с файлами пачки: `glb_syroy` — покрашенная модель, паспорт `gen` (vetka, gpu, группа clore-…, seed), деньги = секунды товара × цена часа + доля накладных;
  • форма без покраски — «не дошёл» с моделью (штатное правило З19); нет файлов с нужным seed (в паспорте seed_*_plus ≠ 0) — ne_provereno, ничего не подставляем;
  • CLI: `run.main` получает `zapusk`, `gen_gruppy`, `gen_image` в dop.
    python3 tools/scout/konveyer/tests/test_clore_v_pasporta.py          (или pytest)"""
import atexit
import json
import os
import shutil
import sys
import tempfile

from PIL import Image, ImageDraw

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..', '..', '..'))
sys.path.insert(0, ROOT)
sys.path.append(os.path.join(ROOT, 'tools', 'scout'))
import remlab_tmp  # noqa: E402
remlab_tmp.use('test_clore_v_pasporta')

from tools.scout.konveyer import clore_v_pasporta as CV  # noqa: E402
from tools.scout.konveyer import kontrakt as K  # noqa: E402
from tools.scout.konveyer import shag_gen_k4 as G4  # noqa: E402

TMP = tempfile.mkdtemp(prefix='clore-v-pasp-')
atexit.register(shutil.rmtree, TMP, ignore_errors=True)
VYR = os.path.join(TMP, 'vyrezki')
PAKET = os.path.join(TMP, 'paket')
os.makedirs(VYR)
os.makedirs(PAKET)
NOMERA = [f'112923:50000000000000000{i:02d}' for i in range(3)]
IMG = 'ghcr.io/x/mesh-pixal3d-trial@sha256:' + 'b' * 64

rows = {}
for n, nomer in enumerate(NOMERA):
    p = os.path.join(VYR, nomer.replace(':', '_') + '.rgba.png')
    im = Image.new('RGBA', (400, 300), (0, 0, 0, 0))
    ImageDraw.Draw(im).rectangle((60, 60, 340, 240), fill=(20 * n + 10, 80, 120, 255))
    im.save(p)
    rows[nomer] = {'role': 'комод', 'name': f'тест {n}', 'input_png_sha256': K.sha_fayla(p)}
with open(os.path.join(VYR, 'inputs.json'), 'w', encoding='utf-8') as f:
    json.dump(rows, f, ensure_ascii=False)


def setup_function(_f=None):
    """Папка пачки — чистая у каждого теста (файлы прежнего теста не должны подменять отсутствие)."""
    shutil.rmtree(PAKET, ignore_errors=True)
    os.makedirs(PAKET)


def polozhit(nomer, stadii=('forma', 'kraska'), seed=42):
    for s in stadii:
        with open(os.path.join(PAKET, f'{nomer.replace(":", "_")}-{s}-{seed}-0.glb'), 'wb') as f:
            f.write(f'glTF {s}'.encode())


def itogi(**sek):
    with open(os.path.join(PAKET, 'itogi.jsonl'), 'w', encoding='utf-8') as f:
        for nomer, s in sek.items():
            f.write(json.dumps({'sku': nomer, 'itog': 'gotov', '_wall_s': s}) + '\n')


def kontekst(zapusk):
    dop = {'vyrezki': VYR, 'gen_image': IMG, 'gen_gruppy': ['clore-100450'], 'gen_stop_pauza_s': 0, 'zapusk': zapusk}
    return K.Kontekst(papka_progona=tempfile.mkdtemp(prefix='run-', dir=TMP), versiya_koda='t', dop=dop, potolok=15.0)


def tovary(kt, nomera, popytka=None):
    out = []
    for n in nomera:
        t = K.Tovar(n, K.papka_tovara(kt.papka_progona, n))
        os.makedirs(t.papka, exist_ok=True)
        dst = t.novyj_put('rgba')
        shutil.copyfile(os.path.join(VYR, n.replace(':', '_') + '.rgba.png'), dst)
        t.fayly['rgba'] = dst
        if popytka:
            t.popytka = dict(popytka)
        out.append(t)
    return out


def test_gotovye_fajly_stanovyatsya_pasportom_gen():
    polozhit(NOMERA[0])
    polozhit(NOMERA[1])
    itogi(**{NOMERA[0]: 60.0, NOMERA[1]: 90.0})
    z = CV.Zapusk(PAKET, cena_chasa=0.5, nakladnye=0.1, mashina='100450')
    kt = kontekst(z)
    res = G4.run_paket(tovary(kt, NOMERA[:2]), kt)
    assert len(z.komandy) == 2 and '--stop-only' in z.komandy[1]               # запуск и гашение той же группы — как у Salad, гашение ничего не делает
    for n, sek in ((NOMERA[0], 60.0), (NOMERA[1], 90.0)):
        r = res[n]
        assert r.status == 'proshla', r.prichina
        with open(r.vyhod['glb_syroy'], 'rb') as f:
            assert f.read() == b'glTF kraska'
        g = r.pasport['gen']
        assert g['vetka'] == 'wangp/hunyuan3d21+pixal3d' and g['gpu'].startswith('RTX 5090') and g['gruppa'] == 'clore-100450' and g['seed'] == 42
        assert g['forma_glb'].endswith('-forma-42-0.glb') and g['pogashena']
        assert abs(r.dollary - round(sek * 0.5 / 3600 + 0.05, 4)) < 1e-9, r.dollary


def test_forma_bez_kraski_i_net_seed():
    polozhit(NOMERA[0], stadii=('forma',))
    kt = kontekst(CV.Zapusk(PAKET))
    r = G4.run_paket(tovary(kt, NOMERA[:1]), kt)[NOMERA[0]]
    assert r.status == 'ne_proshla' and r.prichina.startswith('не дошёл: покраска') and r.prichina.endswith('модель без краски'), r.prichina
    polozhit(NOMERA[2])                                                         # файлы есть только с seed 42, а в паспорте seed_formy_plus = 1 → штатный seed 43
    kt2 = kontekst(CV.Zapusk(PAKET))
    r2 = G4.run_paket(tovary(kt2, NOMERA[2:], popytka={'seed_formy_plus': 1}), kt2)[NOMERA[2]]
    assert r2.status == 'ne_provereno' and not r2.vyhod, (r2.status, r2.prichina)


def test_peredelka_tolko_iz_togo_chto_est_v_pachke():
    polozhit(NOMERA[0])
    z = CV.Zapusk(PAKET)
    assert 'нет seed 43 в пачке' in z.net_peredelki(NOMERA[0], {'seed_formy_plus': 1}, 'zerno_plus1')
    assert 'нет seed 43 в пачке' in z.net_peredelki(NOMERA[0], {'seed_tekstury_plus': 1}, 'zerno_tekstury')
    assert z.net_peredelki(NOMERA[0], {}, 'povtor_zadaniya') == ''              # те же файлы на месте — повтор задания их и возьмёт
    for parametry in ({'foto_glavnoe': 1}, {'put': 'mv'}):                      # пачка посчитана по первому фото — другого в ней нет
        assert 'другого фото' in z.net_peredelki(NOMERA[0], parametry, 'x'), parametry
    polozhit(NOMERA[0], seed=43)                                                # новое зерно заказано пачкой — переделка идёт
    assert z.net_peredelki(NOMERA[0], {'seed_formy_plus': 1}, 'zerno_plus1') == ''


def test_cli_podmenyaet_dop(monkeypatch):
    from tools.scout.konveyer import run as RUN
    uvideli = {}
    monkeypatch.setattr(RUN, 'chitat_dop', lambda put: {'a': 1})

    def fake_main(argv):
        uvideli['dop'] = RUN.chitat_dop(None)
        uvideli['argv'] = argv
        return 0
    monkeypatch.setattr(RUN, 'main', fake_main)
    assert CV.main(['--paket', PAKET, '--mashina', '100450', '--spisok', 'x.txt', '--papka', 'p']) == 0
    d = uvideli['dop']
    assert d['a'] == 1 and isinstance(d['zapusk'], CV.Zapusk) and d['gen_gruppy'] == ['clore-100450'] and d['gen_image'].startswith('ghcr.io/')
    assert d['peredelka_dostupna'] == d['zapusk'].net_peredelki
    assert uvideli['argv'] == ['--spisok', 'x.txt', '--papka', 'p']


def test_potok_gonit_kazhdyj_prishedshij_tovar_srazu():
    """Товары приходят по одному: каждый — отдельный запуск штатных шагов, повторно готовый не гоним, отказ формы/покраски паспорта не требует."""
    papka = os.path.join(TMP, 'papka-potok')
    os.makedirs(os.path.join(papka, NOMERA[0].replace(':', '_', 1)))
    with open(os.path.join(papka, NOMERA[0].replace(':', '_', 1), 'pasport.json'), 'w', encoding='utf-8') as f:
        json.dump({'shagi': [{'imya': 'gen', 'status': 'proshla', 'vremya_s': 1.5}, {'imya': 'forma', 'status': 'proshla', 'vremya_s': 7.0}]}, f)
    zapuski, shag = [], {'n': 0}

    def itog(sku, kak):
        with open(os.path.join(PAKET, 'itogi.jsonl'), 'a', encoding='utf-8') as f:
            f.write(json.dumps({'sku': sku, 'itog': kak}) + '\n')

    def sleep(_s):                                                              # «время идёт»: на каждом опросе приходит следующий товар
        shag['n'] += 1
        itog(*[(NOMERA[1], 'gotov'), (NOMERA[2], 'kraska_fail')][shag['n'] - 1])

    def zapusk(cmd):
        zapuski.append(cmd)
        return 0
    itog(NOMERA[0], 'gotov')
    assert CV.potok(PAKET, papka, 3, ['--papka', papka, '--potolok', '5'], opros_s=0, zapusk=zapusk, sleep=sleep) == 0
    sku = [c[c.index('--spisok') + 1] for c in zapuski]
    assert len(zapuski) == 2 and [open(p, encoding='utf-8').read().strip() for p in sku] == NOMERA[:2]
    assert all(c[c.index('--paket') + 1] == PAKET and '--papka' in c and '--potok' not in c for c in zapuski)
    zh = [json.loads(x) for x in open(os.path.join(PAKET, 'potok.jsonl'), encoding='utf-8')]
    assert [z['sku'] for z in zh] == NOMERA[:2] and zh[0]['shagi']['forma']['vremya_s'] == 7.0
    assert CV.potok(PAKET, papka, 3, ['--papka', papka], opros_s=0, zapusk=zapusk, sleep=sleep) == 0   # повторный запуск не гонит готовое
    assert len(zapuski) == 2


def test_potok_kopit_partiyu_i_dobivaet_hvost():
    papka = os.path.join(TMP, 'papka-potok2')
    os.makedirs(papka, exist_ok=True)
    zapuski = []
    for n in NOMERA:
        with open(os.path.join(PAKET, 'itogi.jsonl'), 'a', encoding='utf-8') as f:
            f.write(json.dumps({'sku': n, 'itog': 'gotov'}) + '\n')

    def zapusk(cmd):
        zapuski.append([x.strip() for x in open(cmd[cmd.index('--spisok') + 1], encoding='utf-8')])
        return 0
    assert CV.potok(PAKET, papka, 3, ['--papka', papka], opros_s=0, zapusk=zapusk, sleep=lambda s: None, partiya=2) == 0
    assert zapuski == [NOMERA[:2], NOMERA[2:]]                                   # партия 2, хвост 1 — когда пачка машины отдана целиком


def test_potok_stoit_pri_otkaze_run_i_ne_otmechaet_tovary():
    papka = os.path.join(TMP, 'papka-potok3')
    os.makedirs(papka, exist_ok=True)
    for n in NOMERA:
        with open(os.path.join(PAKET, 'itogi.jsonl'), 'a', encoding='utf-8') as f:
            f.write(json.dumps({'sku': n, 'itog': 'gotov'}) + '\n')
    chislo = []
    assert CV.potok(PAKET, papka, 3, ['--papka', papka], opros_s=0, zapusk=lambda c: chislo.append(1) or 5, sleep=lambda s: None, partiya=3) == 5
    assert len(chislo) == 1 and not os.path.exists(os.path.join(PAKET, 'potok.jsonl'))   # отказ «только с main» не превращается в «сделано»


if __name__ == '__main__':
    import pytest
    sys.exit(pytest.main([__file__, '-q']))
