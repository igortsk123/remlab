"""Паспорт деталей (Z3199): материал детали из карточки, приоритет источников, защита семейств, честное «не знаю».
Разбор ткани подменён заглушкой (настоящий — material_karty.razobrat, Z3198), чтобы тест не зависел от чужой ветки.
Номера/ID товаров — только в названиях тестов и примерах; в правилах и коде их нет."""
import json
import os
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import pasport_detalej as PD  # noqa: E402

PR = PD.zagruzit_pravila()


def razobrat_stub(nazvanie, kategorii=None):
    """тот же контракт, что у material_karty.razobrat: klass, slovo, metall — только нужные тесту слова"""
    t = (nazvanie or '').lower()
    r = {'klass': None, 'slovo': None, 'metall': None}
    for slovo, klass in (('велюр', 'velour'), ('рогожк', 'rogozhka'), ('букле', 'boucle'), ('шенилл', 'chenille'), ('ткан', 'fabric')):      # «ткань» без класса — общий класс, как у настоящего разбора
        if slovo in t:
            r.update(klass=klass, slovo=slovo)
            break
    if 'хром' in t:
        r['metall'] = {'klass': 'chrome', 'slovo': 'хром'}
    return r


def karta(name, params=None):
    return {'name': name, 'params': params or {}, 'category_path': '', 'cat_role': None}


def det(i, rol, grani=100):
    return {'id': i, 'rol': rol, 'grani': grani}


def sobrat(k, detali, kp=None, hesh=None):
    return PD.sobrat(k, detali, razobrat=razobrat_stub, klass_paka_po_detali=kp or {}, hesh=hesh or {'product_id': 'tst', 'input_sha256': 'a', 'pack_sha256': 'b'}, pravila=PR)


def po_id(p):
    return {x['part_id']: x for x in p['parts']}


def test_velyur_hrom_razneseny_po_rolyam():
    """«Велюр/Хром» в названии: каркас — хром (pbr, пресет), остаток пака — велюр из библиотеки, тон с фото, и обе стороны защищены друг от друга"""
    p = sobrat(karta('Офисное кресло Шерман Велюр Серый/Хром'), [det('d0', 'karkas')], {'ostatok': 'myagkaya'})
    x = po_id(p)
    assert x['d0']['material'] == 'chrome' and x['d0']['texture_source'] == 'pbr' and x['d0']['tone_source'] == 'material_preset'
    assert 'fabric' in x['d0']['protected_from']
    assert x['ostatok']['material'] == 'velour' and x['ostatok']['texture_source'] == 'library' and x['ostatok']['tone_source'] == 'photo'
    assert x['ostatok']['texture_required'] is True
    assert 'metal' in x['ostatok']['protected_from'] and 'fabric' not in x['ostatok']['protected_from']
    assert x['d0']['pack_ids'] == ['d0'] and x['ostatok']['pack_ids'] == []
    assert PD.proverit(p, PR) == []


def test_ostatok_ne_dokazan_geometriej():
    """остаток пака обивкой не объявляется как доказанный: уверенность «косвенная» и пометка в доказательствах"""
    x = po_id(sobrat(karta('Стул Лайтен Рогожка Зеленый'), [det('d0', 'nozhka')], {'d0': 'metall'}))['ostatok']
    assert x['uverennost'] == 'kosvenno' and any('не доказано геометрией' in e for e in x['evidence'])


def test_harakteristika_detali_vazhnee_nazvaniya():
    """явная характеристика ножек (дерево) важнее слов названия; «Металл» + «Хром» в названии = хром"""
    p = sobrat(karta('Стул Рогожка Серый', {'Материал ножек': 'Массив бука'}), [det('d1', 'nozhka')])
    assert po_id(p)['d1']['material'] == 'wood_beech' and po_id(p)['d1']['evidence'][0].startswith('характеристика «Материал ножек»')
    p = sobrat(karta('Кресло Велюр Серый/Хром', {'Материал ножек (опор)': 'Металл'}), [det('d1', 'nozhka')])
    assert po_id(p)['d1']['material'] == 'chrome' and len(po_id(p)['d1']['evidence']) == 2


def test_harakteristika_obivki_vazhnee_nazvaniya():
    """явная характеристика обивки сильнее ткани в названии (пункт 1 приоритета выше пункта 2): в названии «Рогожка», в «Материал обивки» — велюр → велюр.
    Название без характеристики по-прежнему даёт ткань, а «прочая» характеристика (общее «Материал») названия не перебивает"""
    k = karta('Стул Лайтен Рогожка Зеленый', {'Материал обивки': 'Велюр'})
    x = po_id(sobrat(k, [det('d0', 'nozhka')], {'ostatok': 'myagkaya'}))['ostatok']
    assert x['material'] == 'velour'      # остаток пака — всегда «косвенно» (не доказан геометрией), но материал — из характеристики
    assert x['evidence'][0].startswith('характеристика «Материал обивки»') and not any('название' in e for e in x['evidence'])
    x = po_id(sobrat(karta('Стул Лайтен Рогожка Зеленый'), [det('d0', 'nozhka')], {'ostatok': 'myagkaya'}))['ostatok']
    assert x['material'] == 'rogozhka' and x['evidence'][0].startswith('название')
    x = po_id(sobrat(karta('Стул Лайтен Рогожка Зеленый', {'Материал': 'Велюр'}), [det('d0', 'nozhka')], {'ostatok': 'myagkaya'}))['ostatok']
    assert x['material'] == 'rogozhka'


def test_istochnik_koda_v_pasporte():
    """зависимость разбора карточки (коммит material_karty) переходит из входа сборки в паспорт; не передана — null"""
    ik = {'material_karty_commit': 'abc1234', 'material_karty_sha256': 'f' * 64}
    assert sobrat(karta('Стул Велюр'), [det('d0', 'nozhka')], hesh={'product_id': 'tst', 'input_sha256': 'a', 'pack_sha256': 'b', 'istochnik_koda': ik})['istochnik_koda'] == ik
    assert sobrat(karta('Стул Велюр'), [det('d0', 'nozhka')])['istochnik_koda'] is None


def test_list_derevo_tolko_po_paku_pri_obivke_ne_derevo():
    """тонкий лист, названный деревом ТОЛЬКО паком, у изделия с обивочной тканью в названии и без слов о дереве в карточке — unknown (может быть обивкой), а не wood_unknown.
    Ножки/каркас, лист при слове о дереве в карточке, лист изделия без ткани и лист шкафа (ткани нет по типу) — прежнее решение"""
    kp = {'d14': 'derevo', 'd4': 'derevo'}
    p = sobrat(karta('Диван прямой Онте Велюр Бежевый'), [det('d14', 'list_tonkij', 1889), det('d4', 'karkas', 300)], kp)
    x = po_id(p)
    assert x['d14']['material'] == 'unknown' and x['d14']['status'] == 'unknown' and 'может быть обивкой' in x['d14']['prichina']
    assert x['d14']['evidence'] == ['класс пака: derevo'] and x['d14']['texture_required'] is False
    assert x['d4']['material'] == 'wood_unknown'                                   # ножки и каркас — дерево по паку, как раньше
    x = po_id(sobrat(karta('Диван прямой Онте Велюр Бежевый', {'Материал каркаса': 'Массив бука'}), [det('d14', 'list_tonkij', 1889)], kp))
    assert x['d14']['material'] != 'unknown'                                        # карточка называет дерево — лист остаётся деревом по паку
    x = po_id(sobrat(karta('Диван прямой Онте Велюр Бежевый', {'Материал корпуса': 'ЛДСП 16 мм'}), [det('d14', 'list_tonkij', 1889)], kp))
    assert x['d14']['material'] == 'panel_ldsp'                                     # явная характеристика сильнее: правило трогает только «только по паку»
    x = po_id(sobrat(karta('Диван прямой Онте Велюр Бежевый'), [det('d14', 'list_tonkij', 1889)], {'d14': 'korpusnaya'}))
    assert x['d14']['material'] == 'panel_unknown'                                  # правило — только про класс «дерево»
    x = po_id(sobrat(karta('Письменный стол Лесли Береза'), [det('d14', 'list_tonkij', 1889)], kp))
    assert x['d14']['material'] == 'wood_unknown'                                   # ткани в названии нет
    x = po_id(sobrat(karta('Шкаф Флавир Букле Кремовый'), [det('d14', 'list_tonkij', 1889)], kp))
    assert x['d14']['material'] == 'wood_unknown'                                   # у шкафа обивки нет по типу (спор — в признаках изделия)


def test_korpusnaya_mebel_bez_materiala_panel_po_tipu():
    """у корпусной мебели (прихожая, шкаф…) крупные панели, которым ни карточка, ни пак материала не назвали, — panel_unknown по типу изделия (слабо, «косвенно»);
    фурнитура и каркас по типу не определяются; явная характеристика и класс пака сильнее; не корпусная мебель — по-прежнему unknown"""
    dd = [det('d10', 'list_tonkij', 66101), det('d2', 'panel', 5000), det('d3', 'fasad', 3000), det('d1', 'furnitura', 400), det('d4', 'karkas', 287)]
    x = po_id(sobrat(karta('Прихожая Неста 77x190 Графитовый'), dd))
    for i in ('d10', 'd2', 'd3'):
        assert x[i]['material'] == 'panel_unknown' and x[i]['uverennost'] == 'kosvenno' and x[i]['status'] == 'planned' and x[i]['evidence'][0].startswith('тип изделия')
    assert x['d1']['material'] == 'unknown' and x['d4']['material'] == 'unknown'
    x = po_id(sobrat(karta('Прихожая Неста 77x190 Графитовый', {'Материал корпуса': 'Массив бука'}), dd))
    assert x['d2']['material'] == 'wood_beech'                                      # явная характеристика сильнее типа
    x = po_id(sobrat(karta('Шкаф Флавир Графитовый'), dd, {'d10': 'metall'}))
    assert x['d10']['material'] == 'metal'                                          # класс пака сильнее типа
    x = po_id(sobrat(karta('Диван прямой Онте Графитовый'), dd))
    assert x['d10']['material'] == 'unknown' and x['d2']['material'] == 'unknown'   # не корпусная мебель — по типу не решаем


def test_cvet_ne_material():
    """«Цвет корпуса = Велюр» — это цвет, а не материал корпуса: корпус берётся из «Материал корпуса»"""
    p = sobrat(karta('Шкаф Флавир Букле', {'Цвет шкафа: Цвет корпуса': 'Велюр', 'Материал корпуса': 'ЛДСП 16 мм'}), [det('d2', 'panel')])
    assert po_id(p)['d2']['material'] == 'panel_ldsp'


def test_cvet_nozhek_ne_material():
    """«Цвет ножек = Дуб» — оттенок, а не порода: ножки берутся из «Материал ножек»"""
    p = sobrat(karta('Стул Серый', {'Цвет каркаса': 'Дуб', 'Материал каркаса': 'Металл'}), [det('d1', 'karkas')])
    assert po_id(p)['d1']['material'] == 'metal'


def test_pole_spinki_ne_karkas():
    """«Материал каркаса: Материал спинки = Экокожа» — про спинку, на каркас не переходит"""
    p = sobrat(karta('Кресло Серое', {'Материал каркаса: Материал спинки': 'Экокожа'}), [det('d1', 'karkas')])
    assert po_id(p)['d1']['material'] != 'ecoleather'


def test_tonkij_list_hrom_ne_rasprostranyaetsya():
    """тонкий лист при «Хром» в названии и классе пака «металл» — просто металл, косвенно: хром назван опорам, а на листе бликов может не быть"""
    x = po_id(sobrat(karta('Кресло Велюр/Хром'), [det('d5', 'list_tonkij'), det('d0', 'karkas')], {'d5': 'metall'}))
    assert x['d5']['material'] == 'metal' and x['d5']['uverennost'] == 'kosvenno'
    assert x['d0']['material'] == 'chrome'


def test_shkaf_bez_obivki():
    """«Букле» в названии шкафа: остаток пака обивкой не объявляется, корпус — из его характеристики; без выделенной паспортом поверхности ткань — только признак изделия (однотон)"""
    k = karta('Распашной шкаф Флавир 3-120x250 Букле Кремовый', {'Материал корпуса': 'ЛДСП 16 мм'})
    k['cat_role'] = 'шкаф'
    p = sobrat(k, [det('d2', 'panel')], {'ostatok': 'myagkaya'})
    assert [x['part_id'] for x in p['parts']] == ['d2'] and po_id(p)['d2']['material'] == 'panel_ldsp'
    spor = [x for x in p['priznaki_izdeliya'] if x.get('spor')]      # ткань в названии шкафа не теряется: признак изделия со спором правил
    assert len(spor) == 1 and spor[0]['material'] == 'boucle' and 'однотон' in spor[0]['spor']
    assert not [x for x in sobrat(karta('Стул Лайтен Рогожка Зеленый'), [det('d2', 'nozhka')])['priznaki_izdeliya'] if x.get('spor')]
    p = sobrat(k, [det('d3', 'fasad')], {'d3': 'myagkaya', 'ostatok': 'myagkaya'})      # фасад шкафа: ткань карточки подтверждена — деталь «фасад-обивка» (Астра), остатка нет
    assert po_id(p)['d3']['material'] == 'boucle' and po_id(p)['d3']['role'] == 'fasad_obivka' and 'ostatok' not in po_id(p)
    p = sobrat(karta('Стул Лайтен Рогожка Зеленый'), [det('d2', 'nozhka')], {'ostatok': 'myagkaya'})
    assert 'ostatok' in po_id(p)


def test_fasad_obivka_u_korpusnoj_mebeli():
    """решение Астры: у корпусной мебели — деталь «фасад-обивка», если ткань подтверждают данные карточки, а паспорт пака выделяет поверхность (роль фасад или класс «мягкая»).
    Без подтверждённой ткани, без выделенной поверхности, при явной характеристике фасада и при пересечении с зеркалом — однотон и причина"""
    dd = [det('d0', 'fasad', 3000), det('d1', 'panel', 5000), det('d2', 'list_tonkij', 60000), det('d3', 'furnitura', 300)]
    k = karta('Шкаф Флавир Букле Кремовый')
    p = sobrat(k, dd, {'d1': 'korpusnaya', 'd2': 'myagkaya'})
    x = po_id(p)
    assert x['d0']['material'] == 'boucle' and x['d0']['role'] == 'fasad_obivka' and x['d0']['texture_required'] is True and x['d0']['uverennost'] == 'kosvenno'
    assert x['d2']['material'] == 'boucle' and x['d2']['role'] == 'fasad_obivka'       # поверхность выделена классом «мягкая»
    assert x['d1']['material'] == 'panel_unknown' and x['d3']['material'] == 'unknown'  # корпус и фурнитура — не ткань
    assert [y['spor'] for y in p['priznaki_izdeliya']] == [None] and not PD.proverit(p)
    x = po_id(sobrat(karta('Шкаф Флавир Кремовый'), dd, {'d2': 'myagkaya'}))               # ткани в карточке нет — фасад не обивка
    assert x['d0']['material'] == 'panel_unknown' and x['d2']['material'] == 'panel_unknown' and x['d0']['role'] == 'fasad'
    for par in ({'Материал': 'Велюр'}, {'Материал обивки': 'Ткань'}):          # общее поле «Материал» и «ткань» без класса — не подтверждение класса ткани
        x = po_id(sobrat(karta('Шкаф Флавир Кремовый', par), dd))
        assert x['d0']['material'] == 'panel_unknown' and x['d0']['role'] == 'fasad'
    x = po_id(sobrat(karta('Шкаф Флавир Кремовый', {'Материал обивки': 'Велюр'}), dd))    # явная характеристика обивки с классом — подтверждение
    assert x['d0']['material'] == 'velour' and x['d0']['role'] == 'fasad_obivka'
    x = po_id(sobrat(karta('Шкаф Флавир Букле Кремовый', {'Материал фасада': 'МДФ'}), dd))  # явная характеристика фасада сильнее
    assert x['d0']['material'] != 'boucle' and x['d0']['role'] == 'fasad'
    x = po_id(sobrat(karta('Шкаф Флавир Букле Кремовый'), [det('d1', 'panel', 5000)]))        # поверхности обивки в паспорте нет
    assert x['d1']['material'] == 'panel_unknown'
    p = sobrat(karta('Шкаф Флавир Букле Кремовый (1 зеркало)'), dd)                            # зеркало пересекает ткань — ткань снимается
    p, otk = PD.dobavit_zerkala(p, [{'part_id': 'zerkalo1', 'uv_islands': ['o1'], 'evidence': ['p21'], 'peresekaetsya_s': ['d0']}], PR)
    assert not otk and po_id(p)['d0']['material'] == 'unknown' and 'зеркал' in po_id(p)['d0']['prichina'] and po_id(p)['d0']['status'] == 'unknown'
    assert not PD.proverit(p)
    assert sobrat(karta('Диван Онте Велюр Бежевый'), [det('d0', 'fasad', 3000)])['parts'][0]['role'] == 'fasad'    # не корпусная мебель: своя логика обивки


def test_pak_na_drugoj_setke_ne_planned():
    """число граней входа не равно числу граней пака — индексы граней не годятся: детали пака geometry_mismatch, а не planned"""
    k = karta('Кресло Велюр/Хром')
    h = {'product_id': 'x', 'input_sha256': 'a', 'pack_sha256': 'b', 'input_granej': 99990, 'pack_granej': 100000}
    p = sobrat(k, [det('d1', 'karkas')], {}, h)
    assert p['pack_matches_input'] is False and po_id(p)['d1']['status'] == 'geometry_mismatch'
    assert not PD.proverit(p)
    h['input_granej'] = 100000
    p = sobrat(k, [det('d1', 'karkas')], {}, h)
    assert p['pack_matches_input'] is True and po_id(p)['d1']['status'] == 'planned'
    p = sobrat(k, [det('d1', 'karkas')], {}, {'product_id': 'x', 'input_sha256': 'a', 'pack_sha256': 'b'})
    assert p['pack_matches_input'] is None and po_id(p)['d1']['status'] == 'planned'


def test_zerkalo_iz_nazvaniya_priznak_a_geometriya_potom():
    """«(2 зеркала)» в названии — признак изделия, деталью не становится; зеркальные детали добавляет геометрия (dobavit_zerkala), грани вычитаются из перекрытой металлической"""
    p = sobrat(karta('Шкаф-купе Orma Soft 2 (2 зеркала)'), [det('d0.0', 'panel')], {'d0.0': 'metall'})
    assert p['priznaki_izdeliya'][0]['material'] == 'mirror' and p['priznaki_izdeliya'][0]['kolichestvo'] == 2
    assert all(x['material'] != 'mirror' for x in p['parts'])
    p, otk = PD.dobavit_zerkala(p, [{'part_id': 'zerkalo1', 'uv_islands': ['o77', 'o78'], 'evidence': ['p21: острова UV'], 'peresekaetsya_s': ['d0.0']}], PR)
    z = po_id(p)['zerkalo1']
    assert not otk and z['material'] == 'mirror' and z['subtract'] == ['d0.0'] and z['texture_source'] == 'pbr' and 'fabric' in z['protected_from']
    assert not PD.proverit(p)


def test_zerkalo_bez_priznaka_bez_geometrii_i_s_ne_toj_detalyu_otkaz():
    """нет зеркала в карточке и нет слова человека — отказ; нет геометрии — отказ; перекрытая деталь не из паспорта — отказ; с подтверждением человека — запись"""
    p = sobrat(karta('Прихожая Неста'), [det('d0', 'panel')], {})
    assert p['priznaki_izdeliya'] == []
    p, otk = PD.dobavit_zerkala(p, [{'part_id': 'z1', 'uv_islands': ['o1']}], PR)
    assert otk and len(p['parts']) == 1
    p, otk = PD.dobavit_zerkala(p, [{'part_id': 'z1', 'uv_islands': ['o1']}], PR, podtverzhdeno_chelovekom=True)
    assert not otk and 'z1' in po_id(p)
    assert po_id(p)['z1']['evidence'] == ['зеркало подтвердил человек: да']
    p, otk = PD.dobavit_zerkala(p, [{'part_id': 'z9', 'uv_islands': ['o9']}], PR, podtverzhdeno_chelovekom='TG 1734')
    assert 'зеркало подтвердил человек: TG 1734' in po_id(p)['z9']['evidence']
    p, otk = PD.dobavit_zerkala(p, [{'part_id': 'z2'}, {'part_id': 'z3', 'uv_islands': ['o2'], 'peresekaetsya_s': ['dX']}], PR, podtverzhdeno_chelovekom=True)
    assert len(otk) == 2 and 'z2' not in po_id(p) and 'z3' not in po_id(p)
    p['parts'][-1]['subtract'] = ['net_takoj']
    assert any('subtract' in e for e in PD.proverit(p))


def test_protivorechie_klassa_paka_fiksiruetsya_vybor_ne_menyaetsya():
    """«Хром» в названии и класс пака «дерево» у каркаса: материал остаётся хромом, спор записан; совпадение источников спора не даёт"""
    x = po_id(sobrat(karta('Кресло Велюр/Хром'), [det('d0', 'karkas')], {'d0': 'derevo'}))['d0']
    assert x['material'] == 'chrome' and x['protivorechiya'] == [{'istochnik': 'класс пака', 'material': 'wood_unknown', 'slovo': 'derevo'}]
    x = po_id(sobrat(karta('Кресло Велюр/Хром'), [det('d0', 'karkas')], {'d0': 'metall'}))['d0']
    assert x['material'] == 'chrome' and x['protivorechiya'] == []


def test_zerkalnaya_sborka_ne_zerkalo():
    """«Зеркальная сборка» в характеристиках — симметричная сборка мебели, признака зеркала нет; «зеркальный фасад» — есть"""
    assert sobrat(karta('Гостиная Мишель', {'Зеркальная сборка': 'Да'}), [det('d0', 'panel')])['priznaki_izdeliya'] == []
    assert sobrat(karta('Шкаф Орма', {'Фасад': 'зеркальный фасад'}), [det('d0', 'panel')])['priznaki_izdeliya'][0]['material'] == 'mirror'


def test_nazvanie_obrezano():
    """название оборвано на «(Ткань:» — признак в паспорте, класс ткани не придумывается"""
    p = sobrat(karta('Шкаф-купе Orma Soft 2 (1 зеркало) (Ткань:'), [det('d0', 'panel')])
    assert p['nazvanie_obrezano'] is True and len(p['nehvatka']) == 1
    assert sobrat(karta('Шкаф-купе Orma Soft 2 (1 зеркало)'), [det('d0', 'panel')])['nehvatka'] == []
    assert sobrat(karta('Шкаф-купе Orma Soft 2 (1 зеркало)'), [det('d0', 'panel')])['nazvanie_obrezano'] is False
    assert sobrat(karta('Шкаф-купе Orma Soft 2 (1 зеркало) (Ткань'), [det('d0', 'panel')])['nazvanie_obrezano'] is True      # скобка не закрыта, двоеточия нет


def test_bukle_ne_buk():
    """слово «Букле» не превращается в породу дерева «бук»"""
    assert PD.material_po_slovam('Букле Молочный', PR)[0] is None
    assert PD.material_po_slovam('Массив бука', PR)[0] == 'wood_beech'


def test_nazvanie_dub_ne_poroda():
    """«Дуб Барбера» в названии — оттенок декора, породу дерева не доказывает: деталь без своих характеристик остаётся unknown"""
    p = sobrat(karta('Стол Харрел Дуб Барбера'), [det('d3', 'stoleshnica')])
    assert po_id(p)['d3']['material'] == 'unknown' and po_id(p)['d3']['status'] == 'unknown' and po_id(p)['d3']['prichina']


def test_klass_paka_slabyj_istochnik():
    p = sobrat(karta('Тумба Графитовый'), [det('d4', 'fasad')], {'d4': 'korpusnaya'})
    x = po_id(p)['d4']
    assert x['material'] == 'panel_unknown' and x['uverennost'] == 'kosvenno' and x['evidence'] == ['класс пака: korpusnaya']


def test_net_paka_detalej():
    """нет деталей — одна явная «неизвестная поверхность», а не пустой паспорт"""
    p = sobrat(karta('Вешалка Изи'), [])
    assert [x['part_id'] for x in p['parts']] == ['vse'] and p['parts'][0]['status'] == 'unknown'
    assert PD.proverit(p, PR) == []


def test_tonkij_list_obivkoj_ne_stanovitsya():
    """тонкий лист у товара с велюром в названии обивкой не объявляется: он берёт класс пака, а без него — unknown"""
    p = sobrat(karta('Кресло Велюр Серый'), [det('d5', 'list_tonkij'), det('d6', 'list_tonkij')], {'d5': 'metall'})
    x = po_id(p)
    assert x['d5']['material'] == 'metal' and x['d5']['uverennost'] == 'kosvenno'
    assert x['d6']['material'] == 'unknown'
    assert all(v['material'] != 'velour' for k, v in x.items() if k != 'ostatok')


def test_proverit_lovit_oshibki():
    p = sobrat(karta('Кресло Велюр/Хром'), [det('d0', 'karkas')], {'ostatok': 'myagkaya'})
    p['parts'][0]['status'] = 'planned'
    p['parts'][0]['material'] = 'unknown'
    assert any('материал неизвестен' in e for e in PD.proverit(p, PR))
    p = sobrat(karta('Кресло Велюр/Хром'), [det('d0', 'karkas')], {'ostatok': 'myagkaya'})
    p['parts'][0]['evidence'] = []
    assert any('без доказательства' in e for e in PD.proverit(p, PR))
    p = sobrat(karta('Кресло Велюр/Хром'), [det('d0', 'karkas')], {'ostatok': 'myagkaya'})
    p['parts'][0]['protected_from'].append('metal')
    assert any('собственного семейства' in e for e in PD.proverit(p, PR))
    p = sobrat(karta('Кресло Велюр/Хром'), [det('d0', 'karkas')], {'ostatok': 'myagkaya'})
    p['rules_version'] = 'x'
    assert any('rules_version' in e for e in PD.proverit(p, PR))


def test_pravila_polnye():
    """каждый материал из слов и из класса пака имеет свойства; ID товаров в правилах нет"""
    sv = PR['svojstva']
    for _, mat in PR['slova_materialov']['список']:
        assert mat in sv or mat.startswith('wood_'), mat
    for kl, mat in PR['klass_paka_v_material'].items():
        if kl != '_':
            assert mat in sv, mat
    assert not re.search(r'\bn\d{1,3}\b', json.dumps(PR))
    assert not re.search(r'\bn\d{1,3}\b', open(PD.__file__, encoding='utf-8').read())


def test_shema_soglasovana_s_kodom():
    sh = json.load(open(PD.SCHEMA_PUT, encoding='utf-8'))
    part = sh['properties']['parts']['items']['properties']
    assert tuple(part['status']['enum']) == PD.STATUSY and tuple(part['uverennost']['enum']) == PD.UVERENNOST
    assert sh['properties']['rules_version']['enum'] == [PR['version']]
    p = sobrat(karta('Кресло Велюр/Хром'), [det('d0', 'karkas')], {'ostatok': 'myagkaya'})
    assert set(sh['required']) <= set(p)
    for x in p['parts']:
        assert set(sh['properties']['parts']['items']['required']) <= set(x)
