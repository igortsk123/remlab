"""23.12, P-034: замечание о пропорциях меша мягкой мебели и света против каталога (forma_zamechanie.py) — не брак."""
import json
import struct

from tools.scout.konveyer import forma_razmery as FRZ
from tools.scout.konveyer import forma_zamechanie as FZ
from tools.scout.konveyer import povtor as PV
from tools.scout.konveyer import shag_forma as SF


def glb(path, mn, mx, scale=1.0, trans=(0, 0, 0)):
    """Минимальный GLB: один узел с масштабом и сдвигом, один меш; границы POSITION заданы, вершины не нужны (читаются только границы)."""
    j = {'asset': {'version': '2.0'}, 'scenes': [{'nodes': [0]}], 'scene': 0,
         'nodes': [{'mesh': 0, 'scale': [scale] * 3, 'translation': list(trans)}],
         'meshes': [{'primitives': [{'attributes': {'POSITION': 0}}]}],
         'accessors': [{'componentType': 5123, 'count': 3, 'type': 'VEC3', 'min': list(mn), 'max': list(mx)}]}
    b = json.dumps(j).encode()
    b += b' ' * (-len(b) % 4)
    with open(path, 'wb') as f:
        f.write(struct.pack('<4sII', b'glTF', 2, 12 + 8 + len(b)) + struct.pack('<I4s', len(b), b'JSON') + b)


def test_kreslo_alex_zamechanie():
    """Числа кресла Alex с кадра 23.12: меш 1,989 : 0,969 : 1,108, каталог 80 × 87 × 80 — лучшая раскладка 1,89×."""
    r = FZ.proverit([1.989, 0.969, 1.108], [80, 87, 80], 'кресло')
    assert r['primenimo'] and not r['ok'] and r['kod'] == 'ne_proporcii', r
    assert 1.8 < r['chisla']['neravnomernost'] < 2.0, r['chisla']


def test_torsher_loong_zamechanie():
    r = FZ.proverit([0.969, 1.993, 0.497], [40, 195, 40], 'торшер')
    assert not r['ok'] and r['kod'] == 'ne_proporcii' and 2.2 < r['chisla']['neravnomernost'] < 2.5, r


def test_rovnoe_ne_zamechanie():
    kub = FZ.proverit([0.8, 0.87, 0.8], [80, 87, 80], 'кресло')
    assert kub['primenimo'] and kub['ok'], kub
    torsher = FZ.proverit([0.4, 1.95, 0.4], [40, 195, 40], 'торшер напольный')
    assert torsher['ok'], torsher
    assert FZ.proverit([0.9, 0.9, 2.1], [210, 90, 90], 'диван')['ok']      # диван повернут на 90°: форма та, оси другие — не «пропорции»


def test_lezhit_kogda_forma_verna_no_vverh_ne_y():
    r = FZ.proverit([2.1, 0.9, 0.9], [90, 210, 90], 'пуф')                   # высота каталога 210, а длинная ось модели — x: лежит
    assert not r['ok'] and r['kod'] == 'lezhit' and r['chisla']['neravnomernost'] <= 1.05, r


def test_roli_ne_prilozhimo():
    for rol in ('шкаф', 'комод', 'стул', 'кресло садовое', None, ''):
        assert not FZ.proverit([1.9, 0.9, 1.1], [80, 87, 80], rol)['primenimo'], rol
    assert FZ.proverit([1.9, 0.9, 1.1], [0, 87, 80], 'кресло')['primenimo'] is False        # нет меры каталога
    assert FZ.proverit([1.9, 0.9, 1.1], [80, None, 80], 'кресло')['primenimo'] is False


def test_vyklyuchatel():
    R = dict(FZ.pravila(), enabled=False)
    assert not FZ.proverit([1.989, 0.969, 1.108], [80, 87, 80], 'кресло', R)['primenimo']


def test_zamechanie_ne_brak():
    """Слово владельца: бракует только человек (исключение — корпусные, TG 4332). Текст не должен попасть в код брака ne_po_razmeram."""
    r = FZ.proverit([1.989, 0.969, 1.108], [80, 87, 80], 'кресло')
    assert not r['prichina'].startswith(FRZ.BRAK) and 'брак' not in r['prichina'].lower()
    assert 'размерами каталога' not in r['prichina']
    assert SF.kod_prichiny(r['prichina']) != 'ne_po_razmeram'
    assert 'ne_proporcii' not in PV.PRICHINY and 'lezhit' not in PV.PRICHINY    # в переделки и браки конвейера не подключено
    assert not FRZ.primenimo('кресло', FRZ.pravila()) and not FRZ.primenimo('торшер', FRZ.pravila())        # forma_razmery мягкое и свет не берёт: брака кодом нет


def test_gabarit_glb_po_granicam_i_uzlu(tmp_path):
    p = str(tmp_path / 'a.glb')
    glb(p, (0, 0, 0), (10000, 5000, 2000), scale=0.0002, trans=(-1.0, -0.5, -0.2))      # квантованная копия: размах = граница × масштаб
    g = FZ.gabarit_glb(p)
    assert [round(x, 3) for x in g] == [2.0, 1.0, 0.4], g


def test_katalog_svodka(tmp_path):
    glb(str(tmp_path / '1_1.glb'), (0, 0, 0), (10000, 4900, 5600), scale=0.0002)      # 2,00 : 0,98 : 1,12 — кресло Alex
    glb(str(tmp_path / '1_2.glb'), (0, 0, 0), (4000, 4350, 4000), scale=0.0002)       # 0,80 : 0,87 : 0,80 — ровное
    tsv = tmp_path / 'k.tsv'
    tsv.write_text('msid\trol\tsh\tv\tg\n1_1\tкресло\t80\t87\t80\n1_2\tкресло\t70\t87\t70\n1_3\tкресло\t80\t87\t80\n1_4\tкресло\t\t\t\n', encoding='utf-8')
    rez = FZ.katalog(str(tsv), str(tmp_path))
    assert [r.get('kod') for r in rez] == ['ne_proporcii', '', 'net_glb', 'net_razmerov'], rez
    s = FZ.svodka(rez, FZ.pravila())
    assert 'кресл | 4 | 1 | 1 | 0 | 0 | 2 | 1 | 0 | 50.0 %' in s, s


def test_prior_razmer_pod_voprosom_ne_sudim():
    """❓64: размер, выведенный по роли (`role_prior`) или правилом формы (`shape_rule`), подставной — форму по нему не судим, даже при явном перекосе.
    Происхождение — по осям из `dims_evidence` («w:param h:param d:role_prior»). Источник `prior` при `value_source: param` — число магазина, приором определены только
    единицы (см/мм): такой размер честный и судится (поправка 23.12: сперва ошибочно считал `prior` подставным)."""
    pri = FZ.proverit([1.989, 0.969, 1.108], [80, 87, 80], 'кресло', dims_source='w:param h:param d:role_prior')
    assert not pri['primenimo'] and pri['ok'] and pri['kod'] == 'razmer_pod_voprosom' and pri['prichina'].startswith(FZ.PODVOPROSOM), pri
    for ds in ('w:prior h:prior d:role_prior', 'w:shape_rule:transformer h:shape_rule:transformer d:shape_rule:transformer'):   # ❓66: глубина по роли у дивана — под вопросом
        assert FZ.proverit([1.989, 0.969, 1.108], [80, 87, 80], 'диван', dims_source=ds)['kod'] == 'razmer_pod_voprosom', ds
    for ds in ('w:prior h:prior d:prior', 'w:prior h:prior d:drawing', 'w:title-triple h:title-triple d:title-triple', 'w:param h:plaus d:param'):   # число магазина/чертежа — судим
        assert FZ.proverit([1.989, 0.969, 1.108], [80, 87, 80], 'кресло', dims_source=ds)['primenimo'], ds
    ok = FZ.proverit([1.989, 0.969, 1.108], [80, 87, 80], 'кресло', dims_source='param:3')
    assert ok['primenimo'] and ok['kod'] == 'ne_proporcii'
    assert FZ.proverit([1.989, 0.969, 1.108], [80, 87, 80], 'кресло', dims_source='')['primenimo']          # источник не записан — как раньше


def test_odinakovye_razmery_raznyh_form_pod_voprosom(tmp_path):
    glb(str(tmp_path / '2_1.glb'), (0, 0, 0), (10000, 4000, 4000), scale=0.0002)      # 2,0 : 0,8 : 0,8 — скамья
    glb(str(tmp_path / '2_2.glb'), (0, 0, 0), (10000, 9000, 10000), scale=0.0002)     # 2,0 : 1,8 : 2,0 — квадратный пуф
    glb(str(tmp_path / '2_3.glb'), (0, 0, 0), (10000, 4100, 4000), scale=0.0002)      # та же скамья другого цвета: форма та же
    glb(str(tmp_path / '2_4.glb'), (0, 0, 0), (4000, 4400, 4000), scale=0.0002)       # одиночный размер
    tsv = tmp_path / 'k.tsv'
    tsv.write_text('msid\trol\tsh\tv\tg\tdims_source\tname\n2_1\tпуф\t110\t45\t51\tparam:3\tСкамья\n2_2\tпуф\t110\t45\t51\tparam:3\tПуф\n'
                   '2_3\tпуф\t110\t45\t51\tparam:3\tСкамья 2\n2_4\tпуф\t40\t44\t40\tparam:3\tПуф малый\n', encoding='utf-8')
    rez = FZ.katalog(str(tsv), str(tmp_path))
    assert [r['kod'] for r in rez[:3]] == ['razmer_pod_voprosom'] * 3
    assert 'у 3 разных мешей' in rez[0]['prichina']                                 # три разных файла: две скамьи и пуф
    assert all(not r['primenimo'] and r['ok'] for r in rez[:3]) and 'разных мешей' in rez[0]['prichina']
    assert rez[3]['primenimo']                                                      # одиночный размер судится
    f = tmp_path / 'na-pochinku.tsv'
    assert FZ.na_pochinku(rez, str(f)) == 3
    txt = f.read_text(encoding='utf-8')
    assert 'Скамья' in txt and '110×45×51' in txt and FZ.PODVOPROSOM in txt and 'Пуф малый' not in txt


def test_odinakovye_razmery_podtverzhden_kartochkoj_sudim(tmp_path):
    """Две строки: один размер, меши разной формы. Размер сверен с карточкой (`mcp:3`, `page:3`) — метки нет, форму судим; без сверки (`param:3`) — «под вопросом»."""
    glb(str(tmp_path / '4_1.glb'), (0, 0, 0), (10000, 4000, 4000), scale=0.0002)      # скамья 2,0 : 0,8 : 0,8
    glb(str(tmp_path / '4_2.glb'), (0, 0, 0), (10000, 9000, 10000), scale=0.0002)     # квадратный пуф 2,0 : 1,8 : 2,0
    for ds, pod in (('mcp:3', False), ('page:3', False), ('param:3', True)):
        tsv = tmp_path / 'k.tsv'
        tsv.write_text(f'msid\trol\tsh\tv\tg\tdims_source\n4_1\tпуф\t110\t45\t51\t{ds}\n4_2\tпуф\t110\t45\t51\t{ds}\n', encoding='utf-8')
        rez = FZ.katalog(str(tsv), str(tmp_path))
        assert [r['kod'] == 'razmer_pod_voprosom' for r in rez] == [pod, pod], (ds, rez)
        assert all(r['primenimo'] for r in rez) is (not pod)                         # сверенный размер — форму судим, а не пропускаем
    assert FZ.podtverzhden('w:page h:page d:page', FZ.pravila()) and not FZ.podtverzhden('prior:2 prior:1', FZ.pravila())


def test_odinakovye_razmery_tekst_fida_podtverzhdaet(tmp_path):
    """Торшер 51×164×51, в фиде «Высота светильника 1,64м, диаметр абажура 51см» — метка снимается; такой же размер у соседа без текста — остаётся (директор ❓75)."""
    R = FZ.pravila()
    tekst = 'Высота светильника 1,64м, диаметр абажура 51см, диаметр основания 26см, сетевой шнур длиной 2м, с напольным выключателем'
    assert FZ.podtverzhdeno_tekstom(tekst, [51, 164, 51], R)
    assert not FZ.podtverzhdeno_tekstom(tekst, [42, 164, 42], R)                     # высота совпала, остальных мер в тексте нет
    assert not FZ.podtverzhdeno_tekstom('шнур длиной 2м', [51, 164, 51], R) and not FZ.podtverzhdeno_tekstom('', [51, 164, 51], R)
    # дыры, найденные мутациями приёмки r4:
    assert not FZ.podtverzhdeno_tekstom('диаметр 51см, ширина 51см', [51, 164, 51], R)                     # высота обязательна: две меры без высоты не подтверждают
    assert FZ.podtverzhdeno_tekstom('высота 1,64м, диаметр 51см', [51, 164, 42], R)                         # Ш≠Г: хватает высоты и одной из двух мер
    assert FZ.podtverzhdeno_tekstom('высота 1640 мм, диаметр 510 мм', [51, 164, 51], R)                     # миллиметры — это /10, не сантиметры
    assert not FZ.podtverzhdeno_tekstom('164 смотри, диаметр 51 см', [51, 164, 51], R)                     # «164 смотри» — не 164 см
    assert FZ.podtverzhdeno_tekstom('высота 164 см, диаметр 52 см', [51, 164, 51], R)                       # допуск 1 см включительно
    assert not FZ.podtverzhdeno_tekstom('высота 164 см, диаметр 52,5 см', [51, 164, 51], R)                 # 1,5 см — уже нет
    glb(str(tmp_path / '5_1.glb'), (0, 0, 0), (4000, 9000, 4000), scale=0.0002)       # узкий торшер 0,8 : 1,8 : 0,8
    glb(str(tmp_path / '5_2.glb'), (0, 0, 0), (10000, 9000, 10000), scale=0.0002)     # широкий: форма другая
    glb(str(tmp_path / '5_3.glb'), (0, 0, 0), (4000, 9000, 4000), scale=0.0002)       # узкий, как первый, но текста в фиде нет
    tsv = tmp_path / 'k.tsv'
    tsv.write_text(f'msid\trol\tsh\tv\tg\tdims_source\tname\ttekst\n5_1\tторшер\t51\t164\t51\tparam:3\tТоршер А\t{tekst}\n5_2\tторшер\t51\t164\t51\tparam:3\tТоршер Б\t\n'
                   '5_3\tторшер\t51\t164\t51\tparam:3\tТоршер В\t\n', encoding='utf-8')
    rez = FZ.katalog(str(tsv), str(tmp_path))
    assert rez[0]['kod'] != 'razmer_pod_voprosom' and rez[0]['primenimo']            # подтверждён текстом фида — судим по форме
    assert [r['kod'] for r in rez[1:]] == ['razmer_pod_voprosom'] * 2                # соседи без текста: размер у разных по форме мешей — под вопросом


def test_nan_v_mere_i_cikl_uzlov_ne_ok(tmp_path):
    """Приёмка r5 З1/З2: NaN в мере каталога — не тихое «ок», а «нет размеров»; цикл узлов в битом GLB — строка «oshibka», прогон не падает."""
    nan = float('nan')
    assert not FZ.proverit([0.8, 0.87, 0.8], [80, nan, 80], 'кресло')['primenimo']
    assert not FZ.proverit([0.8, nan, 0.8], [80, 87, 80], 'кресло')['primenimo']
    glb(str(tmp_path / '6_1.glb'), (0, 0, 0), (4000, 4000, 4000), scale=0.0002)
    j = {'asset': {'version': '2.0'}, 'scenes': [{'nodes': [0]}], 'nodes': [{'children': [1]}, {'children': [0]}]}      # узлы ссылаются друг на друга
    b = json.dumps(j).encode()
    b += b' ' * (-len(b) % 4)
    (tmp_path / '6_2.glb').write_bytes(struct.pack('<4sII', b'glTF', 2, 20 + len(b)) + struct.pack('<I4s', len(b), b'JSON') + b)
    tsv = tmp_path / 'k.tsv'
    tsv.write_text('msid\trol\tsh\tv\tg\n6_1\tпуф\t40\tnan\t40\n6_2\tпуф\t40\t45\t40\n', encoding='utf-8')
    rez = FZ.katalog(str(tsv), str(tmp_path))
    assert rez[0]['kod'] == 'net_razmerov' and rez[1]['kod'].startswith('oshibka'), rez


def test_scrape_podtverzhdaet_razmer():
    """После записи в живую таблицу `dims_source` = scrape (приёмка r4 В1): так записанный размер — со страницы магазина, метку «серии» не получает."""
    assert FZ.podtverzhden('scrape', FZ.pravila()) and FZ.podtverzhden('w:page h:page d:page', FZ.pravila()) and not FZ.podtverzhden('prior:2', FZ.pravila())


def test_odinakovye_razmery_odnoj_formy_sudim(tmp_path):
    glb(str(tmp_path / '3_1.glb'), (0, 0, 0), (10000, 4000, 4000), scale=0.0002)
    glb(str(tmp_path / '3_2.glb'), (0, 0, 0), (10000, 4100, 4000), scale=0.0002)       # другой меш, форма та же — размер не подозрительный
    tsv = tmp_path / 'k.tsv'
    tsv.write_text('msid\trol\tsh\tv\tg\n3_1\tпуф\t110\t45\t45\n3_2\tпуф\t110\t45\t45\n', encoding='utf-8')
    rez = FZ.katalog(str(tsv), str(tmp_path))
    assert all(r['primenimo'] for r in rez), rez
