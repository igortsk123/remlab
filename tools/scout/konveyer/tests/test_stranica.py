"""Страница из паспортов (`konveyer/stranica.py`, § 4.5): паспорт → группа и надпись, по одному на каждую группу; выбор паспорта и модели; расход."""
import glob
import json
import os
import re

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
    ('gotovo', pasport('gotovo', shag('put')), '', 'gotovo', 'Прошёл проверки.'),
    ('forma-kody', pasport('ne_gotovo', shag('put'), shag('forma', 'ne_proshla', 'proporcii: …', chisla={'prichiny_kody': ['proporcii', 'dyra']})), '',
     'forma', 'Брак: пропорции не как у товара, в модели дыра.'),
    ('forma-povtor', pasport('ne_provereno', shag('gen', 'ne_provereno', 'задание x: задание не закончилось за 30 мин'), popytki=[OTKAZ_DYRA]), '',
     'forma', 'Брак: в модели дыра. Повторить не получилось: сервер не успел.'),
    ('forma-glaz', stop('forma', 'ne_provereno', 'форма не проверена: углы: глазом: слабый клин'), '', 'forma_glaz', 'Форму проверить не смогли.'),
    ('forma-glazom-bez-braka', pasport('ne_provereno', shag('forma', 'ne_provereno', 'глазом: пропорции расходятся на 29 % (20–75 %): смотрит глаз', chisla={'polosa': 'glazom'})), '',
     'forma_glaz', 'Форму нужно посмотреть глазами.'),
    ('cvet', stop('cvet', 'ne_proshla', 'часть вне мерки', 'ne_gotovo'), '', 'cvet', 'Брак: цвет не как на фото.'),
    ('razmery', stop('put', 'ne_proshla', 'нет размеров в карточке: известно 2 из 3 габаритов (ширина, высота, глубина)'), '',
     'razmery', 'Не запускали: в карточке нет всех размеров.'),
    ('netfoto', stop('put', 'ne_proshla', 'нет пригодного фото: ни один кадр карточки не прошёл ворота ракурсов', 'ne_gotovo'), '',
     'netfoto', 'Не запускали: нет подходящего фото.'),
    ('netvhoda', stop('put', 'ne_provereno', 'нет вырезки товара: /a/b/9_1.rgba.png (шаг входа не подготовлен)'), '',
     'netvhoda', 'Не запускали: с фото не убран фон.'),
    ('mv-vhod', stop('put', 'ne_provereno', '9:1: в задании одно фото (одиночная вырезка), а пригодных ракурсов 4: v0.png'), '',
     'mv', 'Не запускали: модель по нескольким фото пока не делаем.'),
    ('mv-glaz', stop('put', 'ne_provereno', '9:1: пригодных ракурсов 2 (v0.png, v2.png), но ракурсы не проверены глазом'), '',
     'mv', 'Не запускали: фото несколько, их ещё не посмотрели.'),
    ('mv-drajver', stop('gen', 'ne_provereno', 'путь «несколько фото»: драйвер mv не подключён'), '', 'mv', 'Не запускали: модель по нескольким фото пока не делаем.'),
    ('gen', stop('gen', 'ne_provereno', 'драйвер не оставил сводки (код выхода 2); лог /a/b/c.log'), '', 'gen', 'Генерации нет: запуск сорвался.'),
    ('vrabote', pasport('ne_provereno', shag('put'), shag('gen')), '', 'vrabote', 'Дошли до шага «генерация», дальше не проверяли.'),
    ('prochee', stop('upak', 'ne_proshla', 'больше 5 МБ', 'ne_gotovo'), '', 'prochee', 'Остановились на шаге «сжатие».'),
    ('ne3d', stop('put', 'ne_proshla', 'тип не 3D: роль «ковёр» — в 3D не делаем', 'ne_gotovo'), 'ковёр', 'ne3d', 'Ковёр: кладём плоской картинкой.'),
    ('zerkalo', stop('put', 'ne_provereno', 'нет вырезки товара: x'), 'зеркало', 'zerkalo', 'Зеркало делаем без генерации. Модели пока нет.'),
]


FORMA_NE_PROVERENA = shag('forma', 'ne_provereno', 'форма не проверена: нет ключа')
BRAK_CVETA = shag('cvet', 'ne_proshla', 'брак: цвет')
SLUCHAI += [
    ('cvet-pri-neproverennoj-forme', pasport('ne_gotovo', FORMA_NE_PROVERENA, BRAK_CVETA), '', 'cvet', 'Брак: цвет не как на фото.'),
    ('cvet-pri-neproverennoj-dozalivke', pasport('ne_gotovo', shag('forma'), shag('dozalivka', 'ne_provereno', 'товар бесцветный'), BRAK_CVETA), '',
     'cvet', 'Брак: цвет не как на фото.'),
    ('cvet-posle-otkaza-formy', pasport('ne_gotovo', FORMA_NE_PROVERENA, BRAK_CVETA, popytki=[OTKAZ_DYRA]), '', 'cvet', 'Брак: цвет не как на фото.'),
    ('cvet-na-glaz-ne-brak', pasport('ne_provereno', FORMA_NE_PROVERENA, shag('cvet', 'ne_proshla', 'глазом', chisla={'polosa': 'glazom'})), '',
     'forma_glaz', 'Форму проверить не смогли.'),
]


def _otkaz_bez_peredelki(ne_godem, pochemu):
    """Товар с отказом формы и итогом «переделка не идёт — …» (как пишет run.py)."""
    d = pasport('ne_gotovo', shag('put'), shag('gen'), shag('forma', 'ne_proshla', 'dyra: форма: провал', chisla={'prichiny_kody': ['dyra']}), popytki=[OTKAZ_DYRA])
    d['itog'].update(ne_godem=ne_godem, prichina=f'отказ без переделки: шаг forma: dyra; переделка не идёт — {pochemu}; попыток 1')
    return d


NET_PUT = f"переделка вернулась бы на шаг 'put', а {K.PRICHINA_NET_V_PORYADKE} (gen, forma, cvet) — запускать с shagi.json, где put есть"
SLUCHAI += [
    ('ne-probovali-net-shaga', _otkaz_bez_peredelki(False, NET_PUT), '', 'ne_probovali',
     'Переделку не пробовали: в запуске не было нужного шага. Повторить с полным порядком шагов.'),
    # то же слово при «не годен» (ne_godem=true) или другая причина «не пробовали» (--suho) — прежние группы
    ('ne-probovali-suho-ostalos-forma', _otkaz_bez_peredelki(False, 'переделка в --suho не запускается'), '', 'forma', 'Брак: в модели дыра.'),
    ('ne-godem-ostalos-forma', _otkaz_bez_peredelki(True, NET_PUT), '', 'forma', 'Брак: в модели дыра.'),
]


@pytest.mark.parametrize('d,rol,gruppa,nadpis', [s[1:] for s in SLUCHAI], ids=[s[0] for s in SLUCHAI])
def test_pasport_v_gruppu_i_nadpis(d, rol, gruppa, nadpis):
    assert S.razobrat(d, rol) == (gruppa, nadpis)


@pytest.mark.parametrize('prichina,slovami', [
    ('форма не получена: pull_slow (код выхода 1); лог /a/b/c.log', 'сервер не успел'),
    ('net_fajla: форма не получена — группа закончила работу, GLB товара в выходе нет (код выхода 0); лог /a/b.log', 'сервер не вернул модель'),
    ('net_mashiny: форма не получена — группа остановлена: no_machine, до запуска не дошла (код выхода 1); лог /a/b.log', 'свободного сервера не нашлось'),
    ('net_mashiny: не дошёл: машины погашены; форма не получена — группа остановлена: stopped_outside, до запуска не дошла (код выхода 1); лог /a/b.log', 'машины погашены'),
    ('форма не получена: причина не указана (код выхода 1); лог /a/b/c.log', 'причина не записана'),
    ('форма не получена: novyj_ishod (код выхода 1); лог /a/b/c.log', 'причина не записана'),
    ('что-то новое; лог /a/b/c.log', 'причина не записана'),
])
def test_nadpis_generacii_bez_putej_i_kodov(prichina, slovami):
    assert S.nadpis_generacii(prichina) == slovami


def test_na_stranice_net_kodov_i_chisel_merki(tmp_path):
    """TG 5183: страницу читает владелец — ни кода причины, ни чисел мерки, ни номера товара, ни истории повторов в видимом тексте нет."""
    d = pasport('ne_gotovo', shag('put'), shag('forma', 'ne_proshla', 'novyj_kod: IoU 0,34; ΔE 4,9', chisla={'karta_sm': [1, 2, 3], 'syroj_sm': [4, 5, 6]}),
                popytki=[OTKAZ_DYRA, {'prichina': 'odno: fit'}], dollary_vsego=0.0)
    polozhit(tmp_path, 'a', d)
    S.sobrat([str(tmp_path / 'a')], str(tmp_path / 'str'), {'9:100001': {'name': 'Стул', 'role': 'стул'}})
    vidno = re.sub(r'<style>.*?</style>|<script.*?</script>|<[^>]+>', ' ', (tmp_path / 'str' / 'index.html').read_text(encoding='utf-8'), flags=re.S)
    assert 'Брак: форма не похожа на товар.' in vidno and 'Шаг «цвет» не запускался.' in vidno
    for musor in ('novyj_kod', 'IoU', 'ΔE', '100001', 'пробовали', 'зерно', '1×2×3', 'паспорт'):
        assert musor not in vidno, musor


def test_zagolovok_gruppy_ne_govorit_chto_ne_smogli_kogda_reshaet_glaz(tmp_path):
    d = pasport('ne_provereno', shag('forma', 'ne_provereno', 'глазом: пропорции расходятся на 87 %', chisla={'polosa': 'glazom'}))
    polozhit(tmp_path, 'a', d)
    S.sobrat([str(tmp_path / 'a')], str(tmp_path / 'str'), {'9:100001': {'name': 'Диван', 'role': 'диван'}})
    vidno = re.sub(r'<style>.*?</style>|<script.*?</script>|<[^>]+>', ' ', (tmp_path / 'str' / 'index.html').read_text(encoding='utf-8'), flags=re.S)
    assert 'Форма — посмотреть глазами' in vidno and 'Форму нужно посмотреть глазами.' in vidno
    assert 'не смогли' not in vidno and not re.search(r'\b87\b', vidno)                  # числа мерки на странице владельца не пишем


def test_kazhdaya_gruppa_stranicy_pokryta_sluchaem():
    assert {s[3] for s in SLUCHAI} == {g for g, _, _ in S.GRUPPY}


def test_zerkalo_s_modelyu_iz_konveyera():
    d = pasport('ne_provereno', shag('forma', 'ne_primenyaetsya', 'зеркало: плоскость с фото', vyhod={'glb': ['glb.glb', 'x']}))
    assert S.razobrat(d) == ('zerkalo', 'Зеркало делаем без генерации.')


def test_kartina_s_modelyu_i_bez():
    d = pasport('gotovo', shag('gen', vyhod={'glb': ['glb.glb', 'x']}))
    assert S.razobrat(d, 'картина') == ('ne3d', 'Картина плоская — сделана по фото без генерации.')
    assert S.razobrat(pasport('ne_provereno', shag('put', 'ne_provereno', 'картина: нет вырезки')), 'картина') == ('ne3d', 'Картина плоская — без генерации. Пока не сделана.')


def test_slova_prichin_iz_koda_konveyera():
    """Надписи разбирают причины шагов: переписали причину в коде шага — этот тест падает, а не страница молча уезжает в «прочее»."""
    scout = os.path.dirname(os.path.dirname(HERE))
    src = ''
    for p in glob.glob(os.path.join(os.path.dirname(HERE), '*.py')) + [os.path.join(scout, f) for f in ('views_gate.py', 'no_3d_gate.py', 'salad/trellis/trellis_trial.py')]:
        if os.path.basename(p) != 'stranica.py' and os.path.isfile(p):
            src += open(p, encoding='utf-8').read()
    for slova in ('тип не 3D', 'нет размеров', 'нет пригодного фото', 'нет вырезки', 'не проверены глазом', 'в задании одно фото', 'пригодных ракурсов',
                  'драйвер mv', 'не закончилось за', 'не оставил сводки'):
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


def test_staryj_otkaz_na_vhode_ne_pryachet_svezhij_sboj_generacii(tmp_path):
    polozhit(tmp_path, 'a', stop('put', 'ne_proshla', 'нет размеров в карточке: известно 2 из 3', 'ne_gotovo'), mtime=1000)
    polozhit(tmp_path, 'b', stop('gen', 'ne_provereno', 'драйвер не оставил сводки (код выхода 1); лог x'), mtime=2000)
    vse, _ = S.chitat_progony([str(tmp_path / 'a'), str(tmp_path / 'b')])
    papka, d, povtor = S.vybrat_pasport(vse['9:100001'])
    assert not povtor and papka.startswith(str(tmp_path / 'b'))
    assert S.razobrat(d)[0] == 'gen' and 'запуск сорвался' in S.razobrat(d)[1]


def test_sboj_povtora_ne_pryachet_uzhe_sgenerirovannoe(tmp_path):
    polozhit(tmp_path, 'a', pasport('ne_provereno', shag('put'), shag('gen')), mtime=1000)
    polozhit(tmp_path, 'b', stop('gen', 'ne_provereno', 'задание x: задание не закончилось за 30 мин'), mtime=2000)
    vse, _ = S.chitat_progony([str(tmp_path / 'a'), str(tmp_path / 'b')])
    assert S.vybrat_pasport(vse['9:100001'])[2] is True


def test_model_prezhnej_popytki_ne_nazyvaetsya_otsutstvuyushchej(tmp_path):
    polozhit(tmp_path, 'a', stop('gen', 'ne_provereno', 'задание x: задание не закончилось за 30 мин'), {'glb_syroy.glb': b'g' * 6000})
    res = S.sobrat([str(tmp_path / 'a')], str(tmp_path / 'str'))
    assert res['gruppy'] == {'vrabote': 1}
    assert 'Модель есть от прежней попытки' in (tmp_path / 'str' / 'index.html').read_text(encoding='utf-8')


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
    assert 'прошли проверки: 1' in page and 'брак: 0' in page and 'не доделаны: 2' in page
    assert 'Стул &lt;x&gt;' in page and 'Не запускали.' in page and 'годен' not in page
    assert (out / 'view.html').exists() and len(list((out / 'modeli').glob('*.glb'))) == 1


def _model_progon(itog, sha, *shagi):
    gen = shag('gen', vyhod={'glb_syroy': ['glb_syroy.glb', sha * 64]})
    return pasport(itog, gen, *shagi, nomer='93965:3620374419694125847')


def test_peredelka_ne_zaslonyaet_godnuyu(tmp_path):
    '''Директор 13.12, шкаф 93965:3620374419694125847: новая модель не прошла цвет (ΔE 5,1) — показана прежняя «готово»; лучшая по метке, не по времени.'''
    n = '93965:3620374419694125847'
    polozhit(tmp_path, 'a', _model_progon('gotovo', 'a', shag('cvet')), mtime=1000)
    polozhit(tmp_path, 'b', _model_progon('ne_gotovo', 'b', shag('cvet', 'ne_proshla', 'часть вне мерки: cel (ΔL -5.1, ΔE 5.1)')), mtime=2000)
    vse, _ = S.chitat_progony([str(tmp_path / 'a'), str(tmp_path / 'b')])
    papka, d, povtor = S.vybrat_pasport(vse[n])
    assert povtor and d['itog']['status'] == 'gotovo' and papka.startswith(str(tmp_path / 'a'))
    # ту же модель перепроверили новым правилом и забраковали — прежнее «готово» не воскресает
    polozhit(tmp_path, 'c', _model_progon('ne_gotovo', 'a', shag('forma', 'ne_proshla', 'волны на ровной вставке')), mtime=3000)
    vse, _ = S.chitat_progony([str(tmp_path / x) for x in 'abc'])
    papka, d, povtor = S.vybrat_pasport(vse[n])
    assert not povtor and d['itog']['status'] == 'ne_gotovo' and papka.startswith(str(tmp_path / 'c'))


@pytest.mark.parametrize('isport,chto', [
    (lambda d: d['shagi'][-1].update(status='ne_proshla', prichina=''), 'без причины'),        # «генерации нет» без причины
    (lambda d: d['shagi'][-1].update(status='ne_provereno', prichina=' '), 'без причины'),
    (lambda d: d['itog'].update(status='ne_provereno', prichina=''), 'итог ne_provereno без причины'),
    (lambda d: d.update(popytki=[{'nomer': 2, 'prichina': ''}]), 'повтор не удался'),
])
def test_bez_prichiny_narushenie(isport, chto):
    from tools.scout.konveyer import pasport as P
    d = pasport('ne_provereno', shag('put'), shag('gen', 'ne_provereno', 'нет машины'))
    d.update(skhema=K.SHEMA, versiya_koda='t', vhod={}, put={}, gen={}, dollary_vsego=0.0)
    d['itog'].setdefault('prichina', '')
    d['itog']['prichina'] = d['itog']['prichina'] or 'шаг gen: нет машины'
    for z in d['shagi']:
        z.setdefault('vhod_sha', 'x') if z['status'] == 'proshla' else None
    assert not [x for x in P.proverit_pasport(d) if 'причин' in x], P.proverit_pasport(d)
    isport(d)
    assert any(chto in x for x in P.proverit_pasport(d)), P.proverit_pasport(d)


def _platnyj(vsego, *zahody, istoriya=()):
    """Паспорт только с деньгами: заходы (шаг, долл., длительность)."""
    return {'dollary_vsego': vsego, 'istoriya': [{'kogda': k, 'dollary': x} for k, x in istoriya],
            'shagi': [{'imya': i, 'vhod_sha': 'v', 'dollary': x, 'vremya_s': s} for i, x, s in zahody]}


@pytest.mark.parametrize('pasporta,itogo', [
    ([('9:1', _platnyj(0.1, ('gen', 0.1, 5.0))), ('9:2', _platnyj(0.1, ('gen', 0.1, 5.0))), ('9:3', _platnyj(0.1, ('gen', 0.1, 5.0)))], 0.3),  # пачка: три товара
    ([('9:1', _platnyj(0.1, ('gen', 0.1, 5.0))), ('9:1', _platnyj(0.1, ('gen', 0.1, 5.0)))], 0.1),                               # тот же паспорт в двух прогонах
    ([('9:1', _platnyj(0.1, ('gen', 0.1, 5.0))), ('9:1', _platnyj(0.2, ('gen', 0.1, 5.0), ('chasti', 0.1, 2.0)))], 0.2),         # копия доплатила
    ([('9:1', _platnyj(0.1, ('gen', 0.1, 5.0))), ('9:1', _platnyj(0.0, ('gen', 0.1, 5.0)))], 0.1),                               # взято готовое
    ([('9:1', _platnyj(0.1, ('gen', 0.1, 5.0))), ('9:1', _platnyj(0.1, ('gen', 0.1, 7.5)))], 0.2),                               # повтор того же входа
    ([('9:1', _platnyj(0.3, ('gen', 0.1, 5.0), istoriya=[('t1', 0.1)]))], 0.3),                                                   # архив попыток и остаток
])
def test_rashod_po_platyozham(pasporta, itogo):
    vse = {}
    for i, (nomer, d) in enumerate(pasporta):
        vse.setdefault(nomer, []).append((str(i), d))
    assert S.potracheno(vse) == pytest.approx(itogo)


def test_rashod_odnogo_pasporta_raven_ego_summe_na_zhivyh():
    """Инвариант на настоящих паспортах папок, которые показывает страница конвейеров; в CI их нет."""
    with open(os.path.join(os.path.dirname(S.__file__), 'konvejery.json'), encoding='utf-8') as f:
        maski = [m for k in json.load(f)['konvejery'] for m in k.get('progony') or []]
    puti = [p for m in maski for p in glob.glob(os.path.expanduser(m) + '/*/pasport.json')]
    if not puti:
        pytest.skip('живых паспортов нет')
    plohie = []
    for p in puti:
        try:
            with open(p, encoding='utf-8') as f:
                d = json.load(f)
            summa = sum(S.platezhi_pasporta(d.get('nomer'), d).values())
        except (OSError, ValueError, AttributeError, TypeError):
            continue                                                    # чужой или недописанный живым прогоном файл
        if abs(summa - float(d.get('dollary_vsego') or 0)) > 1e-5:
            plohie.append((p, summa, d.get('dollary_vsego')))
    assert not plohie, plohie[:5]


@pytest.mark.parametrize('prichina, slova', [
    ('proporcii: пропорции модели и карточки расходятся на 245 % (> 75 %); proporcii: силуэт', 'пропорции не как у товара'),
    ('dyra: форма: в модели провал там, где в фото предмет', 'в модели дыра'),
    ('lishnij_kusok: форма: в модели лишнее вне силуэта фото', 'у модели лишний кусок'),
    ('neverna_glubina: построена вглубь', 'глубина не та'),
    ('совмещение формы с фото: IoU 76 % < 90 %; модель без краски', 'не совпала с фото — не красили'),
    ('поза формы по фото не найдена (shape_align rc=3, журнал k3/k3.log)', 'не встала по фото'),
])
def test_otklonyonnaya_forma_nazvana_otklonyonnoj_a_ne_neproverennoj(tmp_path, prichina, slova):
    polozhit(tmp_path, 'a', stop('gen', 'ne_proshla', prichina), {'glb_syroy.glb': b'g' * 6000})
    res = S.sobrat([str(tmp_path / 'a')], str(tmp_path / 'str'))
    html = (tmp_path / 'str' / 'index.html').read_text(encoding='utf-8')
    assert res['gruppy'] == {'forma': 1} and f'Форма отклонена: {slova}.' in html and 'не проверяли' not in html
