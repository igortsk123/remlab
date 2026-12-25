"""`run.py --primenit-pometki` (Z116, директор 25.12): прежние отказы с шага `pometka_vmesto_braka_s` → пометка глазу тем же `K.v_pometku`, итог «на проверке»;
шаги до него (размеры) — брак, как был; файлы не трогаются; повтор ничего не меняет; без ключа — ничего. Без сети, 0 долл.
    python3 tools/scout/konveyer/tests/test_primenit_pometki.py  (или pytest)"""
import contextlib
import fcntl
import io
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..', '..', '..'))
sys.path.insert(0, ROOT)
sys.path.append(os.path.join(ROOT, 'tools', 'scout'))
import remlab_tmp  # noqa: E402
remlab_tmp.use('test_primenit_pometki')

from tools.scout.konveyer import kontrakt as K  # noqa: E402
from tools.scout.konveyer import pasport as P  # noqa: E402
from tools.scout.konveyer import primenit_pometki as PP  # noqa: E402
from tools.scout.konveyer import run as R  # noqa: E402
from tools.scout.konveyer import zamok as ZM  # noqa: E402

POR = ['put', 'forma', 'cvet', 'list']
CFG = {'poryadok': POR, 'obyazatelnye': POR, K.POMETKA_S: 'cvet'}
N_CVET, N_FORMA = '112923:10588882839817258224', '112923:10588882839817258225'


def fayl(papka, imya, tekst):
    put = os.path.join(papka, K.IMYA_FAYLA[imya])
    os.makedirs(papka, exist_ok=True)
    with open(put, 'w', encoding='utf-8') as f:
        f.write(tekst)
    return put


def tovar(koren, nomer, otkaz_na):
    """Паспорт, записанный ДО ключа пометки: шаг `otkaz_na` — брак проверки, остальные прошли."""
    papka = os.path.join(koren, nomer.replace(':', '_', 1))
    p = P.Pasport.otkryt(papka, nomer, 'kod1')
    for imya in POR:
        if imya == otkaz_na:
            rez = K.Rezultat('ne_proshla', prichina='paint_color_check: брак — чужой цвет 6.7 %', chisla={'polosa': 'brak', 'ΔE': 9.0})
        else:
            rez = K.Rezultat('proshla', vyhod={'glb': fayl(papka, 'glb', imya)} if imya == 'list' else {})
        p.zapisat_shag(imya, rez, 'h-' + imya, POR)
    assert p.zapisat_itog(POR)['status'] == 'ne_gotovo', 'до правки отказ — брак'
    return papka


def chitat(papka):
    with open(os.path.join(papka, P.IMYA_FAYLA_PASPORTA), encoding='utf-8') as f:
        return json.load(f)


def test_primenit_pometki():
    with remlab_tmp.tmpdir('konv-pp-') as d:
        pc, pf = tovar(d, N_CVET, 'cvet'), tovar(d, N_FORMA, 'forma')
        glb = open(os.path.join(pc, K.IMYA_FAYLA['glb']), encoding='utf-8').read()
        assert PP.primenit(d, {k: v for k, v in CFG.items() if k != K.POMETKA_S}, log=lambda s: None)['izmeneno'] == {}, 'без ключа — ничего'
        o = PP.primenit(d, CFG, log=lambda s: None)
        assert o['tovarov'] == 2 and list(o['izmeneno']) == [N_CVET], o
        assert o['izmeneno'][N_CVET] == {'shagi': ['cvet'], 'bylo': 'ne_gotovo', 'stalo': 'ne_provereno'}
        z = {x['imya']: x for x in chitat(pc)['shagi']}['cvet']
        assert z['status'] == 'ne_proshla' and K.na_proverke(z) and z['chisla'] == {'polosa': 'glazom', 'polosa_koda': 'brak', 'ΔE': 9.0, 'pometka_koda': True}
        assert z['vhod_sha'] == 'h-cvet' and z['prichina'].startswith('paint_color_check'), 'вход и причина шага — как были: шаг не пересчитан'
        assert chitat(pc)['itog']['status'] == 'ne_provereno' and open(os.path.join(pc, K.IMYA_FAYLA['glb']), encoding='utf-8').read() == glb
        assert chitat(pf)['itog']['status'] == 'ne_gotovo', 'отказ формы (до ключа) — брак, как был'
        assert PP.primenit(d, CFG, log=lambda s: None)['izmeneno'] == {}, 'повтор ничего не меняет'


def test_run_cli():
    with remlab_tmp.tmpdir('konv-pp-cli-') as d:
        pc = tovar(d, N_CVET, 'cvet')
        shagi = os.path.join(d, 'shagi.json')
        cfg = R.zagruzit_konfig(os.path.join(HERE, '..', 'shagi-k6t.json'))
        with open(shagi, 'w', encoding='utf-8') as f:
            json.dump({**json.load(open(os.path.join(HERE, '..', 'shagi-k6t.json'), encoding='utf-8')), 'poryadok': POR, 'obyazatelnye': POR,
                       'shagi': {k: v for k, v in cfg['shagi'].items() if k in POR}}, f, ensure_ascii=False)
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            assert R.main(['--primenit-pometki', '--papka', d, '--shagi', shagi]) == 0
        assert chitat(pc)['itog']['status'] == 'ne_provereno'
        assert list(json.loads(out.getvalue())['izmeneno']) == [N_CVET], 'в stdout — только JSON отчёта (приёмка r11)'
        assert 'пометка вместо брака' in err.getvalue(), 'строки лога — в stderr'


def test_zanyatyj_tovar_propuskaetsya_ostalnye_do_konca():
    """Приёмка r11 25.12: товар держит другой прогон → primenit падал (PasportIzmenyon) и бросал остальные, рядом оставался pasport.json.ne-zapisan-*.
    Теперь занятый — `propushcheno`, его паспорт байт в байт, рядом ничего; следующий по имени папки — помечен."""
    with remlab_tmp.tmpdir('konv-pp-zamok-') as d:
        p1, p2 = tovar(d, N_CVET, 'cvet'), tovar(d, N_FORMA[:-1] + '6', 'cvet')      # p1 раньше по имени папки
        bylo = open(os.path.join(p1, P.IMYA_FAYLA_PASPORTA), 'rb').read()
        put = ZM.put_zamka_tovara(p1)
        os.makedirs(os.path.dirname(put), exist_ok=True)
        fd = os.open(put, os.O_RDWR | os.O_CREAT, 0o644)                             # отдельное открытие = «другой процесс»
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            o = PP.primenit(d, CFG, log=lambda s: None)
        finally:
            os.close(fd)
        assert o['propushcheno'] == {N_CVET: PP.ZANYAT} and list(o['izmeneno']) == [N_FORMA[:-1] + '6'], o
        assert open(os.path.join(p1, P.IMYA_FAYLA_PASPORTA), 'rb').read() == bylo
        assert not [f for p in (p1, p2) for f in os.listdir(p) if 'ne-zapisan' in f], 'рядом с паспортами ничего не осталось'
        assert not [p for p in ZM._tovary if p.startswith(os.path.realpath(d))], 'замки отпущены'
        assert list(PP.primenit(d, CFG, log=lambda s: None)['izmeneno']) == [N_CVET], 'замок снят — помечаем'


if __name__ == '__main__':
    test_primenit_pometki()
    test_run_cli()
    test_zanyatyj_tovar_propuskaetsya_ostalnye_do_konca()
    print('ok')
