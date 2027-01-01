"""Z231: неполный фид не останавливает каталог и цепочку (tools/scout/karantin.py; владелец TG 870/872, Astra 29.12). Без базы и сети.
Три основных исхода: (1) файл целый → всё как обычно; (2) файл читается, но тоньше 90 % основы (Z313; до этого 70 %) → ЧАСТИЧНЫЙ режим (читаемое берём, отсутствующее не трогаем, цепочка идёт);
(3) файл повреждён (ноль читаемых, сбой разбора, не те id, массовая смена артикулов/цен/категорий) → магазин пропущен, остальные идут; общая ошибка → СТОП.
Защитные: все три рубильника выключены в самом файле правил репозитория и при любой ошибке чтения; закрыто при битом/старом/отсутствующем итоге load3;
«нет данных» ≠ «пройдено»; запрет автоснятия подключён во всех трёх обработчиках; кнопки «принять всё равно» в модуле нет.
    ~/venvs/scout/bin/python tools/scout/tests/test_karantin.py"""
import json
import os
import subprocess
import sys
import tempfile
import time

sys.path.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))  # tools/scout — помощник временного
import remlab_tmp  # noqa: E402
remlab_tmp.use('test_karantin')

HERE = os.path.dirname(os.path.abspath(__file__))
SCOUT = os.path.join(HERE, '..')
sys.path.insert(0, SCOUT)
import karantin as K  # noqa: E402

fails = 0


def check(name, cond, extra=''):
    global fails
    print(('OK   ' if cond else 'FAIL ') + name + (f' — {extra}' if not cond and extra else ''))
    fails += 0 if cond else 1


TMP = tempfile.mkdtemp(prefix='karantin-')


def wr(name, obj):
    p = os.path.join(TMP, name)
    with open(p, 'w', encoding='utf-8') as f:
        f.write(obj if isinstance(obj, str) else json.dumps(obj, ensure_ascii=False))
    return p


def rules(main=False, chast=False, snyat=False):
    return K._merge(K.DEFAULTS, {'vklyucheno': main, 'chastichnyj_fajl': {'vklyucheno': chast}, 'ne_snimat_po_otsutstviyu': {'vklyucheno': snyat}})


OFF, CH, SN, MAIN, ALL = rules(), rules(chast=True), rules(snyat=True), rules(main=True), rules(True, True, True)
now = time.time()


def itog(karantin=None, chast=None, neizv=None, dolya=0.01, epoch=None, versiya=1, otsut=None):
    return {'versiya': versiya, 'data': '2026-12-29', 'pisan_epoch': time.time() if epoch is None else epoch, 'karantin': karantin or [], 'chastichnye': chast or [],
            'neizvestnye': neizv or [], 'otsutstvuyut': otsut or [], 'aktivnyh_vsego': 1000, 'karantin_dolya_aktivnyh': dolya}


PART = [{'mid': 900001, 'acc': 11131, 'prev': 16774, 'dolya': 0.6636, 'obnovitsya': 10943}]
POV = [{'mid': 5, 'acc': 0, 'prev': 1000, 'dolya': 0.0, 'rezhim': 'povrezhdennyj', 'prichiny': ['ПВ-читаемых: 0']}]

# ---------------------------------------------------------------------------------------------------------------- рубильники
real = K.load_rules()
check('файл правил репозитория: два рубильника включены (общий и частичный файл), третий выключен', real['vklyucheno'] is True and real['chastichnyj_fajl']['vklyucheno'] is True
      and real['ne_snimat_po_otsutstviyu']['vklyucheno'] is False and not real.get('_oshibka'), str(real.get('_oshibka')))
raw = json.load(open(os.path.join(SCOUT, 'rules', 'karantin-pravila.json'), encoding='utf-8'))
check('в самом файле правил: общий и частичный true, ne_snimat_po_otsutstviyu false', raw.get('vklyucheno') is True and raw['chastichnyj_fajl']['vklyucheno'] is True and raw['ne_snimat_po_otsutstviyu']['vklyucheno'] is False)
check('значения по умолчанию в коде = значения в файле (пороги не разъехались)',
      all(raw['chastichnyj_fajl'][k] == K.DEFAULTS['chastichnyj_fajl'][k] for k in K.DEFAULTS['chastichnyj_fajl'] if k != 'vklyucheno') and raw['cepochka'] == K.DEFAULTS['cepochka']
      and raw['kategorii'] == K.DEFAULTS['kategorii'] and raw['ne_snimat_po_otsutstviyu']['predupredit_posle_dnej'] == K.DEFAULTS['ne_snimat_po_otsutstviyu']['predupredit_posle_dnej'])
bad = K.load_rules(os.path.join(TMP, 'net.json'))
check('нет файла правил → всё выключено, причина названа', not (K.vklyucheno(bad) or K.chastichnyj_vklyuchen(bad) or K.ne_snimat_vklyucheno(bad)) and bad.get('_oshibka'))
check('битый файл / корень не словарь → всё выключено', not K.chastichnyj_vklyuchen(K.load_rules(wr('bit.json', '{не json'))) and not K.ne_snimat_vklyucheno(K.load_rules(wr('sp.json', '[1]'))))
check('«true» строкой / 1 → выключено (включает только настоящее true)', not K.chastichnyj_vklyuchen(K.load_rules(wr('s.json', {'chastichnyj_fajl': {'vklyucheno': 'true'}})))
      and not K.vklyucheno(K.load_rules(wr('i.json', {'vklyucheno': 1}))))
check('блок правил — строка вместо словаря → значения по умолчанию, выключено, не падает', K.load_rules(wr('b.json', {'chastichnyj_fajl': 'вкл'}))['chastichnyj_fajl']['vklyucheno'] is False)
check('настоящее true включает ровно свой рубильник', K.chastichnyj_vklyuchen(K.load_rules(wr('c.json', {'chastichnyj_fajl': {'vklyucheno': True}}))) and not K.ne_snimat_vklyucheno(K.load_rules(wr('c.json', {'chastichnyj_fajl': {'vklyucheno': True}}))))
check('ne_snimat_vklyucheno: ошибка чтения правил → False (как раньше)', K.ne_snimat_vklyucheno({'ne_snimat_po_otsutstviyu': None}) is False)

# ---------------------------------------------------------------------------------------------------------------- гейт цепочки
check('все рубильники выключены: warn → стоп (как раньше), ok → идём', K.reshit_cepochku('warn', ['partial'], itog(chast=PART), now - 5, OFF).stop is True and K.reshit_cepochku('ok', [], None, now, OFF).stop is False)
g = K.reshit_cepochku('ok', [], None, now, CH)
check('1. файл целый (ok) → идём', g.stop is False)
g = K.reshit_cepochku('warn', ['partial'], itog(chast=PART), now - 5, CH)
check('2. частичный файл → цепочка ИДЁТ, строка про «не снимаются» в дайджесте', g.stop is False and any('НЕ снимаются' in s for s in g.stroki), g.prichina)
g = K.reshit_cepochku('warn', ['povrezhden'], itog(karantin=POV), now - 5, CH)
check('3. повреждён один магазин → магазин пропущен, остальные ИДУТ', g.stop is False and any('повреждён файл: mid 5' in s for s in g.stroki), g.prichina)
three = [dict(POV[0], mid=m) for m in (1, 2, 3)]
check('3а. повреждены 3 магазина > лимита 2 → СТОП (общая ошибка)', K.reshit_cepochku('warn', ['povrezhden'], itog(karantin=three), now - 5, CH).stop is True)
check('3б. повреждено 60 % активных → СТОП', K.reshit_cepochku('warn', ['povrezhden'], itog(karantin=POV, dolya=0.6), now - 5, CH).stop is True)
check('3в. чужой код WARN рядом → СТОП', K.reshit_cepochku('warn', ['partial', 'no_original_picture'], itog(chast=PART), now - 5, CH).stop is True)
check('3г. частичный разрешён только своим рубильником: при выключенном (main включён) → СТОП', K.reshit_cepochku('warn', ['partial'], itog(chast=PART), now - 5, MAIN).stop is True)
check('сообщили partial, а в итоге таких магазинов нет → СТОП (расхождение)', K.reshit_cepochku('warn', ['partial'], itog(), now - 5, CH).stop is True)
check('сообщили povrezhden, а карантина в итоге нет → СТОП', K.reshit_cepochku('warn', ['povrezhden'], itog(), now - 5, CH).stop is True)
check('FAIL шага → СТОП (сбой, не предупреждение)', K.reshit_cepochku('FAIL', [], itog(), now, CH).stop is True)
check('warn без кода WARN → СТОП', K.reshit_cepochku('warn', [], itog(chast=PART), now - 5, CH).stop is True)
check('нет итога → СТОП (закрыто)', K.reshit_cepochku('warn', ['partial'], None, now - 5, CH).stop is True)
check('итог другой версии → СТОП', K.reshit_cepochku('warn', ['partial'], itog(chast=PART, versiya=2), now - 5, CH).stop is True)
check('итог старше запуска load3 → СТОП (вчерашний файл)', K.reshit_cepochku('warn', ['partial'], itog(chast=PART, epoch=now - 3600), now - 5, CH).stop is True)
check('частичный файл N дней подряд (chastichnyj_dolgo) — только предупреждение, цепочка идёт', K.reshit_cepochku('warn', ['partial', 'chastichnyj_dolgo'], itog(chast=PART), now - 5, CH).stop is False)
check('otsutstvie_7d при включённом запрете → только предупреждение, строка с числом товаров', (lambda g: g.stop is False and any('автоснятия нет' in s for s in g.stroki))(
    K.reshit_cepochku('warn', ['otsutstvie_7d'], itog(otsut=[{'mid': 9, 'n': 12, 'dnej': 7}]), now - 5, SN)))
OTS = [{'mid': 9, 'n': 12, 'dnej': 7}]
# Z4247: предупреждение otsutstvie_7d — только сигнал, от рубильника запрета снятия НЕ зависит (раньше при выключенном запрете цепочка вставала бы на «чужом коде»)
for _imya, _r in (('все рубильники выключены', OFF), ('включён только частичный файл', CH), ('включён только main', MAIN), ('включены все', ALL)):
    _g = K.reshit_cepochku('warn', ['otsutstvie_7d'], itog(otsut=OTS), now - 5, _r)
    check(f'Z4247: otsutstvie_7d при «{_imya}» → цепочка идёт, строка про 12 товаров в дайджест', _g.stop is False and any('mid 9' in s and '12 товаров' in s for s in _g.stroki), str(_g))
check('Z4247: запрет снятия выключен → в строке так и сказано (снятие идёт как раньше), а не «автоснятия нет»',
      (lambda s: 'запрет автоснятия выключен' in s and 'автоснятия нет' not in s)(K.stroki_signalov(itog(otsut=[dict(OTS[0], snyatie_zapreshcheno=False)]))[0]))
check('Z4247: запрет снятия включён (или поля нет, старый итог) → «автоснятия нет»', all('автоснятия нет' in s for s in K.stroki_signalov(itog(otsut=OTS)) + K.stroki_signalov(itog(otsut=[dict(OTS[0], snyatie_zapreshcheno=True)]))))
check('Z4247: все выключены, otsutstvie_7d + чужой код → СТОП (сигнал не открывает дорогу чужим кодам)', K.reshit_cepochku('warn', ['otsutstvie_7d', 'no_original_picture'], itog(otsut=OTS), now - 5, OFF).stop is True)
check('Z4247: все выключены, warn только с кодом чужим → СТОП как раньше', K.reshit_cepochku('warn', ['no_original_picture'], itog(), now - 5, OFF).stop is True)
check('Z4247: все выключены, итога нет → сигнал всё равно не останавливает (как до Z4247, где его не было), строк нет',
      (lambda g: g.stop is False and g.stroki == [])(K.reshit_cepochku('warn', ['otsutstvie_7d'], None, now - 5, OFF)))
check('Z4247: рубильник включён, итога нет → СТОП (закрыто, как для остальных кодов)', K.reshit_cepochku('warn', ['otsutstvie_7d'], None, now - 5, CH).stop is True)
check('Z4247: warn_kody видит otsutstvie_7d в выводе load3', K.warn_kody('WARN:otsutstvie_7d: mid=9 12 товаров\nDIGEST:!x') == ['otsutstvie_7d'])
check('старые причины при включённом main: shrink → идём, как задумано Z231', K.reshit_cepochku('warn', ['shrink'], itog(karantin=[{'mid': 1, 'acc': 5, 'prev': 10, 'dolya': 0.5}]), now - 5, MAIN).stop is False)
mal = [{'mid': 7, 'cid': '9', 'offers': 3, 'cat_path': 'Мебель / Новое'}]
g = K.reshit_cepochku('warn', ['unknown_category'], itog(neizv=mal), now - 5, MAIN)
check('мало неизвестных категорий (main) → идём, id в очередь разметки', g.stop is False and g.ochered and g.ochered[0]['id'] == '7:9')
check('неизвестных категорий сверх лимита → СТОП', K.reshit_cepochku('warn', ['unknown_category'], itog(neizv=[{'mid': 1, 'cid': str(i), 'offers': 10} for i in range(30)]), now - 5, MAIN).stop is True)
ok, och, txt = K.kategorii_resheniye([{'mid': 1, 'cid': 'стол-кухня', 'offers': 5}], MAIN)
check('категория со словами «стол/кухн» сама ничего не решает: по id в очередь', ok and och[0]['id'] == '1:стол-кухня')
check('101 оффер суммарно > 100 → не ok; 21 id на магазин → не ok', not K.kategorii_resheniye([{'mid': 1, 'cid': '1', 'offers': 101}], MAIN)[0] and not K.kategorii_resheniye([{'mid': 1, 'cid': str(i), 'offers': 1} for i in range(21)], MAIN)[0])
check('warn_kody: коды без повторов, только WARN: в начале строки', K.warn_kody('x WARN:a\nWARN:partial: m=1\nWARN:partial: m=2\n  WARN:b\nWARN:unknown_category: 3') == ['partial', 'unknown_category'])

# ---------------------------------------------------------------------------------------------------------------- режим магазина
def mk(n=1000, art=True, razdely=('Диваны', 'Столы', 'Шкафы', 'Декор')):
    ids = [str(i) for i in range(n)]
    s = K.Sostav(ids=frozenset(ids))
    for k, i in enumerate(ids):
        s.razdel[i] = razdely[k % len(razdely)]
        s.artikul[i] = f'A{i}' if art else None
        s.cena_znach[i] = 1000.0 + k
        s.cena[i] = True
        s.foto[i] = True
        s.kat[i] = f'c{k % 7}'
    return s


def vybor(v, ushlo=None):
    """Сегодняшний состав: те же товары вчера минус ushlo (по умолчанию — ничего), поля копируются."""
    keep = [i for i in v.ids if i not in set(ushlo or [])]
    s = K.Sostav(ids=frozenset(keep))
    for i in keep:
        s.razdel[i], s.artikul[i], s.cena_znach[i], s.cena[i], s.foto[i], s.kat[i] = v.razdel[i], v.artikul[i], v.cena_znach[i], v.cena[i], v.foto[i], v.kat[i]
    return s


v = mk()
R = CH
rz, rez = K.opredelit_rezhim(900, 1500, 1000, 0.60, v, vybor(v, ushlo=[str(i) for i in range(100)]), R)
check('режим ПОЛНЫЙ: принято 90 % основы, файл целый', rz == K.POLNYJ and not K.provaly(rez), str(K.provaly(rez)))
rz, rez = K.opredelit_rezhim(660, 1600, 1000, 660 / 1600, v, vybor(v, ushlo=[str(i) for i in range(340)]), R)
check('режим ЧАСТИЧНЫЙ (как hoff): принято 66 % основы, доля читаемых как обычно, id те же', rz == K.CHASTICHNYJ and not K.provaly(rez), str(K.provaly(rez)))
rz, rez = K.opredelit_rezhim(900, 1000, 1000, 0.90, v, vybor(v, ushlo=[str(i) for i in range(100)]), R)
check('граница 90 % (Z313): принято ровно 90 % → ПОЛНЫЙ', rz == K.POLNYJ)
rz, rez = K.opredelit_rezhim(899, 1000, 1000, 0.90, v, vybor(v, ushlo=[str(i) for i in range(101)]), R)
check('граница 90 % (Z313): принято 89,9 % → ЧАСТИЧНЫЙ', rz == K.CHASTICHNYJ and not K.provaly(rez), str(K.provaly(rez)))
for acc_ in (700, 750, 850):
    ush_ = [str(i) for i in range(1000 - acc_)]
    rz, rez = K.opredelit_rezhim(acc_, round(acc_ / 0.6), 1000, 0.60, v, vybor(v, ushlo=ush_), R)   # доля читаемых как обычно (0,6), id те же
    pl_ = K.plan_chastichnogo(v, vybor(v, ushlo=ush_))
    check(f'дыра Z305 закрыта: принято {acc_ // 10} % основы (было ПОЛНЫЙ) → ЧАСТИЧНЫЙ, снято 0, обнулено 0, не вошли в файл {1000 - acc_} не трогаем',
          rz == K.CHASTICHNYJ and not K.provaly(rez) and pl_['snyato'] == 0 and pl_['obnuleno_cen_i_nalichiya'] == 0 and pl_['net_v_fayle'] == 1000 - acc_, str((rz, pl_)))
check('значение shrink_ratio: файл правил и код = 0,9, и оно меньше 1', raw['chastichnyj_fajl']['shrink_ratio'] == 0.9 == K.DEFAULTS['chastichnyj_fajl']['shrink_ratio'])
rz, rez = K.opredelit_rezhim(500, 1000, None, 0.5, v, vybor(v), R)
check('нет основы (новый магазин) → ПОЛНЫЙ, проверок нет', rz == K.POLNYJ and rez == [])
rz, rez = K.opredelit_rezhim(0, 0, 1000, 0.41, v, K.Sostav(), R)
check('повреждён: ноль читаемых', rz == K.POVREZHDENNYJ and any('ПВ-читаемых' in x for x in K.provaly(rez)))
rz, rez = K.opredelit_rezhim(660, 1600, 1000, 0.90, v, vybor(v, ushlo=[str(i) for i in range(340)]), R)
check('повреждён: доля читаемых ушла от обычной (0,41 при обычной 0,90) — разбор/формат', rz == K.POVREZHDENNYJ and any('ПВ-отсев' in x for x in K.provaly(rez)))
rz, rez = K.opredelit_rezhim(100, 150, 1000, 100 / 150, v, vybor(v, ushlo=[str(i) for i in range(900)]), R)
check('повреждён: почти пусто — 10 % основы < 20 % (это не частичный файл)', rz == K.POVREZHDENNYJ and any('ПВ-мало' in x for x in K.provaly(rez)))
chuzh = K.Sostav(ids=frozenset(f'x{i}' for i in range(700)))
for i in chuzh.ids:
    chuzh.razdel[i], chuzh.artikul[i], chuzh.cena_znach[i], chuzh.cena[i], chuzh.foto[i], chuzh.kat[i] = 'Диваны', None, 1000.0, True, True, 'c1'
rz, rez = K.opredelit_rezhim(700, 1700, 1000, 700 / 1700, v, chuzh, R)
check('повреждён: из принятых в каталоге нет ни одного id (сдвиг/смена схемы)', rz == K.POVREZHDENNYJ and any('ПВ-общие' in x for x in K.provaly(rez)))
s2 = vybor(v, ushlo=[str(i) for i in range(340)])
for i in list(s2.ids)[:100]:
    s2.artikul[i] = 'Z' + i
rz, rez = K.opredelit_rezhim(660, 1600, 1000, 660 / 1600, v, s2, R)
check('повреждён: массовая смена артикулов (15 % общих > 5 %)', rz == K.POVREZHDENNYJ and any('ПВ-артикулы' in x for x in K.provaly(rez)))
s2 = vybor(v, ushlo=[str(i) for i in range(340)])
for i in list(s2.ids)[:200]:
    s2.cena_znach[i] = s2.cena_znach[i] * 3
rz, rez = K.opredelit_rezhim(660, 1600, 1000, 660 / 1600, v, s2, R)
check('повреждён: массовая смена цен (30 % общих выросли втрое > 20 %)', rz == K.POVREZHDENNYJ and any('ПВ-цены' in x for x in K.provaly(rez)))
s2 = vybor(v, ushlo=[str(i) for i in range(340)])
for i in list(s2.ids)[:150]:
    s2.kat[i] = 'другая'
rz, rez = K.opredelit_rezhim(660, 1600, 1000, 660 / 1600, v, s2, R)
check('повреждён: массовая смена категорий (23 % общих > 10 %)', rz == K.POVREZHDENNYJ and any('ПВ-категории' in x for x in K.provaly(rez)))
s2 = vybor(v, ushlo=[str(i) for i in range(340)])
for i in list(s2.ids)[:200]:
    s2.foto[i] = False
rz, rez = K.opredelit_rezhim(660, 1600, 1000, 660 / 1600, v, s2, R)
check('повреждён: у 30 % общих пропало фото', rz == K.POVREZHDENNYJ and any('ПВ-фото-есть' in x for x in K.provaly(rez)))
s2 = vybor(v, ushlo=[str(i) for i in range(340)])
for i in list(s2.ids)[:20]:
    s2.artikul[i] = 'Z' + i
rz, rez = K.opredelit_rezhim(660, 1600, 1000, 660 / 1600, v, s2, R)
check('смена артикулов у 3 % общих (< 5 %) — не повреждение, режим частичный', rz == K.CHASTICHNYJ)
vn = mk(art=False)
rz, rez = K.opredelit_rezhim(660, 1600, 1000, None, vn, vybor(vn, ushlo=[str(i) for i in range(340)]), R)
check('«нет данных» (артикулов нет, обычной доли нет) не блокирует и не считается пройденным', rz == K.CHASTICHNYJ and {'ПВ-артикулы', 'ПВ-отсев'} <= set(K.net_dannyh(rez)))
pl = K.plan_chastichnogo(v, vybor(v, ushlo=[str(i) for i in range(340)]))
check('план частичного: обновится 660, новых 0, нет в файле 340, СНЯТО 0, обнулено 0', (pl['obnovitsya'], pl['novyh'], pl['net_v_fayle'], pl['snyato'], pl['obnuleno_cen_i_nalichiya']) == (660, 0, 340, 0, 0), str(pl))
check('план частичного: разделы «нет в файле» по убыванию', sum(pl['po_razdelam_net_v_fayle'].values()) == 340)
check('mediana_otseva: меньше 5 прогонов → None; иначе медиана', K.mediana_otseva([(100, 40)] * 4) is None and abs(K.mediana_otseva([(100, 40), (100, 41), (100, 42), (100, 40), (100, 41)]) - 0.41) < 1e-9)
nov = [(3491, 1887)] * 14 + [(3491, 0)] * 16   # как mid 109882: 16 дней с 0, потом 14 дней читаемо (свежие первыми)
check('mediana_otseva: магазин стал читаемым насовсем (два свежих совпадают) → норма = свежая доля, а не 0', abs(K.mediana_otseva(nov) - 1887 / 3491) < 1e-9)
check('mediana_otseva: ровно один свежий прогон отличается → всё ещё медиана (один скачок нормой не становится)', abs(K.mediana_otseva([(100, 90)] + [(100, 40)] * 9) - 0.40) < 1e-9)
check('mediana_otseva: два свежих разные между собой (скачут) → медиана', abs(K.mediana_otseva([(100, 90), (100, 70)] + [(100, 40)] * 8) - 0.40) < 1e-9)
check('podryad_chastichnyh: считает только свежую серию', K.podryad_chastichnyh(['partial', 'partial', 'ok', 'partial']) == 2 and K.podryad_chastichnyh(['ok', 'partial']) == 0 and K.podryad_chastichnyh([]) == 0)
check('chislo: «1 200,5» не число (мусор → None), 0 → None, 1200.5 → число', K.chislo('abc') is None and K.chislo(0) is None and K.chislo('1200,5') == 1200.5)

# ---------------------------------------------------------------------------------------------------------------- итог и очередь
ip = os.path.join(TMP, 'itog.json')
it = K.sobrat_itog('2026-12-29', POV, [], 1000, 100, chastichnye=PART, otsutstvuyut=[{'mid': 9, 'n': 3, 'dnej': 7}])
check('итог: пишется атомарно и читается (карантин, частичные, отсутствующие)', K.zapisat_itog(it, ip) and K.prochitat_itog(ip)['chastichnye'] == PART and K.prochitat_itog(ip)['otsutstvuyut'][0]['n'] == 3)
check('итог: нет файла / мусор → None (закрыто); записать некуда → False', K.prochitat_itog(os.path.join(TMP, 'нет.json')) is None and K.prochitat_itog(wr('m.json', 'мусор')) is None
      and K.zapisat_itog(it, os.path.join(TMP, 'нет-папки', 'i.json')) is False)
qp = os.path.join(TMP, 'q.json')
check('очередь разметки: добавлено 1, повтор не дублируется', K.zapisat_ochered([{'id': '7:9', 'offers': 3, 'cat_path': None}], qp, '2026-12-29') == 1
      and K.zapisat_ochered([{'id': '7:9', 'offers': 3, 'cat_path': None}, {'id': '7:10', 'offers': 1, 'cat_path': None}], qp, '2026-12-30') == 1 and len(json.load(open(qp))) == 2)


# ---------------------------------------------------------------------------------------------------------------- CLI-гейт, как зовёт refresh_daily.sh
def gate(res, log_text, rules_path=None, itog_obj=None):
    env = dict(os.environ, SCOUT_KARANTIN_RULES=rules_path or os.path.join(TMP, 'нет-правил.json'), SCOUT_LOAD3_ITOG=os.path.join(TMP, 'gi.json'), SCOUT_KATEGORII_OCHERED=os.path.join(TMP, 'gq.json'))
    if os.path.exists(env['SCOUT_LOAD3_ITOG']):
        os.remove(env['SCOUT_LOAD3_ITOG'])
    if itog_obj is not None:
        wr('gi.json', itog_obj)
    r = subprocess.run([sys.executable, os.path.join(SCOUT, 'karantin.py'), 'gate', res, '--log', wr('gl.txt', log_text), '--start', str(time.time() - 60)], env=env, capture_output=True, text=True)
    return r.returncode, r.stdout


on_ch = wr('on-ch.json', {'chastichnyj_fajl': {'vklyucheno': True}})
rc, out = gate('warn', 'WARN:partial: mid=900001 …\n', None, itog(chast=PART))
check('CLI: правил нет (выключено) + partial → rc 1, стоп', rc == 1 and 'СТОП' in out, out)
rc, out = gate('warn', 'WARN:partial: mid=900001 …\n', on_ch, itog(chast=PART))
check('CLI: рубильник частичного включён + итог → rc 0, строка KARANTIN в журнале', rc == 0 and 'KARANTIN' in out and 'идём' in out, out)
rc, out = gate('warn', 'WARN:partial: x\n', on_ch, None)
check('CLI: включено, но итога нет → rc 1', rc == 1, out)
rc, out = gate('warn', 'WARN:partial: x\nWARN:drawing_index_old: y\n', on_ch, itog(chast=PART))
check('CLI: чужой WARN → rc 1', rc == 1 and 'drawing_index_old' in out, out)
rc, out = gate('FAIL', '', on_ch, itog())
check('CLI: FAIL → rc 1', rc == 1, out)
r = subprocess.run([sys.executable, os.path.join(SCOUT, 'karantin.py'), 'status'], env=dict(os.environ, SCOUT_KARANTIN_RULES=on_ch), capture_output=True, text=True)
check('CLI status: показывает три рубильника', 'chastichnyj_fajl=True' in r.stdout and 'ne_snimat_po_otsutstviyu=False' in r.stdout, r.stdout)

# ---------------------------------------------------------------------------------------------------------------- подключение (структура)
rd = open(os.path.join(SCOUT, 'refresh_daily.sh'), encoding='utf-8').read()
check('refresh_daily.sh: после load3 стоит гейт karantin.py, сбой гейта = exit 1; при ok гейт не зовётся', rd.index('step load3 "$PY" load3.py') < rd.index('karantin.py gate')
      and '[ "${RES[load3]}" = ok ] || "$PY" karantin.py gate' in rd and '"загрузка упала — дальше по цепочке не идём" >> "$LOG"; exit 1; }' in rd)
l3 = open(os.path.join(SCOUT, 'load3.py'), encoding='utf-8').read()
check('load3.py: частичный/повреждённый режим — только под `PART`, итог пишется всегда', 'PART, SNYAT = karantin.chastichnyj_vklyuchen(PR), karantin.ne_snimat_vklyucheno(PR)' in l3
      and 'if PART and prev and not forced:' in l3 and 'karantin.zapisat_itog(' in l3)
check('load3.py: отсутствующие в файле магазина с частичным файлом исключены из пометки missing (not in clist)', 'e.shop_mid not in ({clist})' in l3 and "clist = ','.join(map(str, sorted(chastich))) or '-1'" in l3)
check('load3.py: прежняя пометка «missing → archived через 3» осталась для выключенного рубильника', "status=case when e.missing_runs+1>=3 then 'archived' else 'missing' end" in l3 and 'if SNYAT:' in l3)
_b = l3.index('otsutstvuyut = []')
_blok = l3[_b:l3.index('karantin.sobrat_itog(', _b)]
check('Z4247 load3.py: счёт «не появлялись > N суток» НЕ под `if SNYAT:` (считается при любом рубильнике)', 'if SNYAT:' not in _blok.split('otsutstvuyut.append(')[0]
      and 'where shop_mid in ({mlist}) and status <> \'archived\'' in _blok and "PR['ne_snimat_po_otsutstviyu']['predupredit_posle_dnej']" in _blok)
check('Z4247 load3.py: WARN:otsutstvie_7d и строка `DIGEST:!` для утренней сводки печатаются при любом рубильнике; в итог идёт метка запрета',
      'WARN:otsutstvie_7d:' in _blok and "print(f'DIGEST:!не появлялись в фиде" in _blok and "'snyatie_zapreshcheno': bool(SNYAT)" in _blok)
check('Z4247 load3.py: цикл по магазинам без условия на рубильник (каждый магазин с отсутствующими даёт WARN)', '    for m_, n_ in sorted(cnt.items()):\n        otsutstvuyut.append(' in _blok)
check('Z4247 load3.py: снятие осталось под своим рубильником (`if SNYAT:` → missing_sql без update)', l3.count('if SNYAT:') == 1 and "автоснятие по отсутствию в фиде запрещено" in l3)
check('load3.py: защиты «принять всё равно» не развивались (нет FORCE_SLOVO, снимков, разрешений)', 'FORCE_SLOVO' not in l3 and 'snimok' not in l3.lower() and 'razreshenie' not in l3)
check('load3.py: FORCE_SHRINK работает как раньше', "forced_all = force_env == 'all'" in l3 and "forced_mids = {int(x) for x in re.findall(r'\\d+', force_env)}" in l3)
rc_src = open(os.path.join(SCOUT, 'room_catalog.py'), encoding='utf-8').read()
hc_src = open(os.path.join(SCOUT, 'hall_catalog.py'), encoding='utf-8').read()
check('room_catalog.py и hall_catalog.py: скрытие пропавших (missing_runs+1) под запретом автоснятия', 'if done and not KAR.ne_snimat_vklyucheno():' in rc_src and 'if done and not C.KAR.ne_snimat_vklyucheno():' in hc_src)
check('Z324: room_catalog.py и hall_catalog.py берут порог пропуска из karantin.porog_propuska, а не напрямую из правил комнаты',
      "porog = KAR.porog_propuska(R['shrink_ratio'])" in rc_src and "porog = C.KAR.porog_propuska(R['shrink_ratio'])" in hc_src
      and "< R['shrink_ratio'] * prev[m]" not in rc_src and "< R['shrink_ratio'] * prev[m]" not in hc_src)
ksrc = open(os.path.join(SCOUT, 'karantin.py'), encoding='utf-8').read()
check('karantin.py: чистый модуль — ни базы, ни процессов; кнопки «принять всё равно» нет', 'psql' not in ksrc.lower() and 'subprocess' not in ksrc and 'razreshenie' not in ksrc and 'FORCE_SLOVO' not in ksrc)

# ---------------------------------------------------------------------------------------------------------------- Z324: общий порог пропуска для комнат
check('Z324: рубильник «частичный файл» выключен → порог комнат прежний (0,7) — поведение не меняется', K.porog_propuska(0.7, OFF) == 0.7 and K.porog_propuska(0.7, SN) == 0.7
      and K.porog_propuska(0.7, MAIN) == 0.7 and K.porog_propuska(0.5, OFF) == 0.5)
check('Z324: «частичный файл» включён → не ниже 0,9 (комнаты и load3 решают одинаково)', K.porog_propuska(0.7, CH) == 0.9 and K.porog_propuska(0.7, ALL) == 0.9)
check('Z324: свой порог комнаты выше карантинного — остаётся свой (0,95); ниже — поднимается до 0,9', K.porog_propuska(0.95, CH) == 0.95 and K.porog_propuska(0.5, CH) == 0.9)
check('Z324: правил нет / битые → свой порог, не падает', K.porog_propuska(0.7, K.load_rules(os.path.join(TMP, 'net.json'))) == 0.7
      and K.porog_propuska(0.7, {'chastichnyj_fajl': {'vklyucheno': True, 'shrink_ratio': 'x'}}) == 0.7)
check('Z324: файл правил репозитория сегодня — два рубильника включены, свой порог комнат 0,7 поднимается до 0,9', K.porog_propuska(0.7) == 0.9)
rb = json.load(open(os.path.join(SCOUT, 'rules', 'bedroom-roles.json'), encoding='utf-8'))
rh = json.load(open(os.path.join(SCOUT, 'rules', 'hall-roles.json'), encoding='utf-8'))
check('Z324: свои пороги комнат в bedroom-/hall-roles.json не тронуты (0,7)', rb['shrink_ratio'] == 0.7 and rh['shrink_ratio'] == 0.7)

print('FAIL' if fails else 'OK')
sys.exit(1 if fails else 0)
