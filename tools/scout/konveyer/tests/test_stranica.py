"""Страница из паспортов (`konveyer/stranica.py`, § 4.5): паспорт → группа и надпись, по одному на каждую группу; выбор паспорта и модели; расход."""
import glob
import json
import os

import pytest

from tools.scout.konveyer import kontrakt as K
from tools.scout.konveyer import stranica as S

HERE = os.path.dirname(os.path.abspath(__file__))


def shag(imya, status='proshla', prichina='', **kw):
    return {'imya': imya, 'status': status, 'prichina': prichina, 'chisla': {}, 'vyhod': {}, **kw}


def pasport(status, *shagi, nomer='9:100001', **kw):
    return {'nomer': nomer, 'itog': {'status': status, 'prichina': ''}, 'shagi': list(shagi), 'popytki': [], 'gen': {}, 'dollary_vsego': 0.0, **kw}


def stop(imya, st, pr, itog='ne_provereno'):
    return pasport(itog, shag(imya, st, pr))


OTKAZ_DYRA = {'nomer': 1, 'prichina': 'после отказа', 'otkaz': {'shag': 'forma', 'kod': 'dyra', 'rychag': 'zerno_plus1'}}

SLUCHAI = [
    ('gotovo', pasport('gotovo', shag('put')), '', 'gotovo', 'все машинные проверки пройдены, ждёт приёмки глазом'),
    ('forma-kody', pasport('ne_gotovo', shag('put'), shag('forma', 'ne_proshla', 'proporcii: …', chisla={'prichiny_kody': ['proporcii', 'dyra']})), '',
     'forma', 'пропорции не сходятся с карточкой; в модели дыра там, где на фото предмет'),
    ('forma-povtor', pasport('ne_provereno', shag('gen', 'ne_provereno', 'задание x: задание не закончилось за 30 мин'), popytki=[OTKAZ_DYRA]), '',
     'forma', 'в модели дыра там, где на фото предмет; повтор: платная машина не закончила за 30 мин'),
    ('forma-glaz', stop('forma', 'ne_provereno', 'форма не проверена: углы: глазом: слабый клин'), '', 'forma_glaz', 'проверить не смогли: слабый клин'),
    ('cvet', stop('cvet', 'ne_proshla', 'часть вне мерки', 'ne_gotovo'), '', 'cvet', 'цвет модели не сходится с фото'),
    ('razmery', stop('put', 'ne_proshla', 'нет размеров в карточке: известно 2 из 3 габаритов (ширина, высота, глубина)'), '',
     'razmery', 'в карточке не хватает размера: известно 2 из 3'),
    ('netfoto', stop('put', 'ne_proshla', 'нет пригодного фото: ни один кадр карточки не прошёл ворота ракурсов', 'ne_gotovo'), '',
     'netfoto', 'ни один кадр карточки не подошёл'),
    ('netvhoda', stop('put', 'ne_provereno', 'нет вырезки товара: /a/b/9_1.rgba.png (шаг входа не подготовлен)'), '',
     'netvhoda', 'фото товара без фона не подготовлено'),
    ('mv-vhod', stop('put', 'ne_provereno', '9:1: в задании одно фото (одиночная вырезка), а пригодных ракурсов 4: v0.png'), '',
     'mv', 'подходящих фото 4, а вход для модели по нескольким фото не собран'),
    ('mv-glaz', stop('put', 'ne_provereno', '9:1: пригодных ракурсов 2 (v0.png, v2.png), но ракурсы не проверены глазом'), '',
     'mv', 'фото несколько, их ещё не проверили глазом'),
    ('mv-drajver', stop('gen', 'ne_provereno', 'путь «несколько фото»: драйвер mv не подключён'), '', 'mv', 'модель по нескольким фото ещё не подключена'),
    ('gen', stop('gen', 'ne_provereno', 'драйвер не оставил сводки (код выхода 2); лог /a/b/c.log'), '', 'gen', 'запуск на платной машине сорвался'),
    ('vrabote', pasport('ne_provereno', shag('put'), shag('gen')), '', 'vrabote', 'пройден шаг «генерация», дальше ещё не проверяли'),
    ('prochee', stop('upak', 'ne_proshla', 'больше 5 МБ', 'ne_gotovo'), '', 'prochee', 'остановился на шаге «сжатие»: больше 5 МБ'),
    ('ne3d', stop('put', 'ne_proshla', 'тип не 3D: роль «ковёр» — в 3D не делаем', 'ne_gotovo'), 'ковёр', 'ne3d', 'ковёр: в 3D не делаем'),
    ('zerkalo', stop('put', 'ne_provereno', 'нет вырезки товара: x'), 'зеркало', 'zerkalo', 'зеркало делается кодом; в этом прогоне модели нет'),
]


@pytest.mark.parametrize('d,rol,gruppa,nadpis', [s[1:] for s in SLUCHAI], ids=[s[0] for s in SLUCHAI])
def test_pasport_v_gruppu_i_nadpis(d, rol, gruppa, nadpis):
    assert S.razobrat(d, rol) == (gruppa, nadpis)


@pytest.mark.parametrize('prichina,slovami', [
    ('форма не получена: pull_slow (код выхода 1); лог /a/b/c.log', 'платная машина слишком долго скачивала программу модели'),
    ('форма не получена: причина не указана (код выхода 1); лог /a/b/c.log', 'платная машина не дала модель, причина в прогоне не записана'),
    ('форма не получена: novyj_ishod (код выхода 1); лог /a/b/c.log', 'платная машина не дала модель'),
    ('что-то новое; лог /a/b/c.log', 'генерация не прошла: что-то новое'),
])
def test_nadpis_generacii_bez_putej_i_kodov(prichina, slovami):
    assert S.nadpis_generacii(prichina) == slovami


def test_popytki_slovami_i_povtory_odnoj_strokoj():
    d = {'popytki': [{'prichina': 'odno: fit'}, {'prichina': 'odno: fit+d1'},
                     {'otkaz': {'shag': 'cvet', 'kod': 'cvet', 'rychag': 'pereschet_chastej'}},
                     {'otkaz': {'shag': 'forma', 'kod': 'dyra', 'rychag': 'zerno_plus1'}}]}
    assert S.popytki_slovami(d) == ['генерация по одному фото ×2', 'после отказа на шаге «цвет» — пересчёт цвета по частям',
                                    'после отказа «в модели дыра там, где на фото предмет» — другое зерно генерации']


def test_rychagi_vse_nazvany():
    """Новый рычаг в `povtor.py` без слова здесь читался бы как «повтор» — тогда тест падает."""
    from tools.scout.konveyer import povtor
    with open(povtor.__file__, encoding='utf-8') as f:
        src = f.read()
    for r in S.RYCHAGI:
        assert f"'{r}'" in src, r


def test_kazhdaya_gruppa_stranicy_pokryta_sluchaem():
    assert {s[3] for s in SLUCHAI} == {g for g, _, _ in S.GRUPPY}


def test_zerkalo_s_modelyu_iz_konveyera():
    d = pasport('ne_provereno', shag('forma', 'ne_primenyaetsya', 'зеркало: плоскость с фото', vyhod={'glb': ['glb.glb', 'x']}))
    assert S.razobrat(d) == ('zerkalo', 'зеркало делается кодом')


def test_slova_prichin_iz_koda_konveyera():
    """Надписи разбирают причины шагов: переписали причину в коде шага — этот тест падает, а не страница молча уезжает в «прочее»."""
    scout = os.path.dirname(os.path.dirname(HERE))
    src = ''
    for p in glob.glob(os.path.join(os.path.dirname(HERE), '*.py')) + [os.path.join(scout, f) for f in ('views_gate.py', 'no_3d_gate.py', 'salad/trellis/trellis_trial.py')]:
        if os.path.basename(p) != 'stranica.py' and os.path.isfile(p):
            src += open(p, encoding='utf-8').read()
    for slova in ('тип не 3D', 'нет размеров', 'нет пригодного фото', 'нет вырезки', 'не проверены глазом', 'в задании одно фото', 'пригодных ракурсов',
                  'драйвер mv', 'не закончилось за', 'не оставил сводки', 'известно'):
        assert slova in src, slova


def polozhit(koren, progon, d, fajly=None, mtime=None):
    papka = os.path.join(koren, progon, d['nomer'].replace(':', '_'))
    os.makedirs(papka, exist_ok=True)
    for imya, data in (fajly or {}).items():
        with open(os.path.join(papka, imya), 'wb') as f:
            f.write(data)
    put = os.path.join(papka, 'pasport.json')
    with open(put, 'w', encoding='utf-8') as f:
        json.dump(d, f, ensure_ascii=False)
    if mtime:
        os.utime(put, (mtime, mtime))
    return papka


def test_svezhij_sboj_generacii_ne_stiraet_reshenie(tmp_path):
    staryj = stop('forma', 'ne_proshla', 'dyra: …', 'ne_gotovo')
    novyj = stop('gen', 'ne_provereno', 'задание x: задание не закончилось за 30 мин')
    polozhit(tmp_path, 'a', staryj, mtime=1000)
    polozhit(tmp_path, 'b', novyj, mtime=2000)
    vse, bitye = S.chitat_progony([str(tmp_path / 'a'), str(tmp_path / 'b')])
    papka, d, povtor = S.vybrat_pasport(vse['9:100001'])
    assert not bitye and povtor and d['itog']['status'] == 'ne_gotovo' and papka.startswith(str(tmp_path / 'a'))


def test_sboj_povtora_ne_pryachet_uzhe_sgenerirovannoe(tmp_path):
    polozhit(tmp_path, 'a', pasport('ne_provereno', shag('put'), shag('gen')), mtime=1000)
    polozhit(tmp_path, 'b', stop('gen', 'ne_provereno', 'задание x: задание не закончилось за 30 мин'), mtime=2000)
    vse, _ = S.chitat_progony([str(tmp_path / 'a'), str(tmp_path / 'b')])
    assert S.vybrat_pasport(vse['9:100001'])[2] is True


def test_model_prezhnej_popytki_ne_nazyvaetsya_otsutstvuyushchej(tmp_path):
    polozhit(tmp_path, 'a', stop('gen', 'ne_provereno', 'задание x: задание не закончилось за 30 мин'), {'glb_syroy.glb': b'g' * 6000})
    res = S.sobrat([str(tmp_path / 'a')], str(tmp_path / 'str'))
    assert res['gruppy'] == {'vrabote': 1}
    assert 'модель есть от прежней попытки' in (tmp_path / 'str' / 'index.html').read_text(encoding='utf-8')


def test_svezhij_otkaz_na_vhode_zamenyaet_staroe(tmp_path):
    polozhit(tmp_path, 'a', pasport('gotovo', shag('put')), mtime=1000)
    polozhit(tmp_path, 'b', stop('put', 'ne_proshla', 'нет пригодного фото', 'ne_gotovo'), mtime=2000)
    vse, _ = S.chitat_progony([str(tmp_path / 'b'), str(tmp_path / 'a')])
    assert S.vybrat_pasport(vse['9:100001'])[1]['itog']['status'] == 'ne_gotovo'


def test_model_iz_pasporta_s_tem_zhe_sha_a_snyataya_zapis_po_fajlu(tmp_path):
    cel = b'g' * 6000
    d = pasport('ne_provereno', shag('forma', vyhod={'glb_forma': ['glb_forma.glb', K.sha_dannyh('чужой')]}))
    papka = polozhit(tmp_path, 'a', d, {'glb_forma.glb': cel, 'glb_syroy.glb': cel})
    assert S.fajly_pasporta(papka, d) == {}                                      # sha не тот — записи не верим
    d['shagi'][0]['vyhod'] = {'glb_forma': ['glb_forma.glb', K.sha_fayla(os.path.join(papka, 'glb_forma.glb'))]}
    assert S.model_tovara([(papka, d)])[0] == 'glb_forma'
    d['shagi'] = []                                                              # повтор снял записи шагов, файлы остались
    assert S.model_tovara([(papka, d)])[:2] == ('glb_forma', os.path.join(papka, 'glb_forma.glb'))


def test_rashod_perenesyonnyj_zahod_odin_raz():
    a = pasport('ne_provereno', gen={'gruppa': 'g1', 'paket': 1}, dollary_vsego=0.1)
    b = pasport('ne_provereno', gen={'gruppa': 'g2', 'paket': 2}, dollary_vsego=0.2)
    assert S.potracheno({'9:100001': [('a', a), ('b', dict(a)), ('c', b)]}) == pytest.approx(0.3)


def test_stranica_iz_pasportov(tmp_path):
    polozhit(tmp_path, 'a', pasport('gotovo', shag('put'), nomer='9:100001'), {'glb.glb': b'g' * 6000})
    polozhit(tmp_path, 'a', stop('put', 'ne_proshla', 'нет пригодного фото', 'ne_gotovo') | {'nomer': '9:100002'})
    (tmp_path / 'utro-dopolnenie.json').write_text('{"9:100002": {"verdikt": {"itog": "goden"}}}', encoding='utf-8')
    out = tmp_path / 'str'
    res = S.sobrat([str(tmp_path / 'a')], str(out), {'9:100002': {'name': 'Стул <x>', 'role': 'стул'}}, ['9:100001', '9:100002', '9:100003'])
    page = (out / 'index.html').read_text(encoding='utf-8')
    assert res['n'] == 3 and res['gruppy'] == {'gotovo': 1, 'netfoto': 1, 'prochee': 1}
    assert 'прошли все проверки: 1' in page and 'отказ: 1' in page and 'не обработано: 1' in page
    assert 'Стул &lt;x&gt;' in page and 'паспорта нет' in page and 'годен 1' not in page
    assert (out / 'view.html').exists() and len(list((out / 'modeli').glob('*.glb'))) == 1
