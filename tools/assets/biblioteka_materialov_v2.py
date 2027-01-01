"""ВЕРСИЯ v2 = Z3403 (p15) + Z3473 (p21): добавлен класс «мех» и правило велюра «образец с фото первым»; живой файл Z3403 (вне git) не тронут, переключение — после приёмки.
Z3403 (Z-A04, p15): библиотека материалов — ткани и дерево: класс, физический масштаб, видимость фактуры, натуральность, статус образца;
правило выбора: исполнитель НЕ может взять образец другого класса (или другой породы) без явного решения.
Чистые функции, без БД, сети и номеров товаров (id образцов — только внешние, из библиотек ambientCG/Poly Haven).
Статусы образца: GODEN | UNKNOWN_MASSHTAB | FAKTURA_NE_VIDNA | KRUPNYJ_RISUNOK | KLASS_NE_PODTVERZHDEN | KARANTIN_* | PROVERIT_* | ZHDET_RESHENIE.
Только GODEN отдаёт vybrat(); всё остальное — UNKNOWN/запрет по Астре (§1: «неизвестно» ≠ «успех»)."""
import math
import re

VERSIYA = 'z3403-1+z3473-1'
KLASSY_TKANI = ('букле', 'рогожа', 'велюр', 'шенилл', 'экокожа', 'мех')
SINONIMY = {'рогожка': 'рогожа', 'рогожа': 'рогожа', 'букле': 'букле', 'велюр': 'велюр', 'шенилл': 'шенилл', 'экокожа': 'экокожа', 'гладкая': 'гладкая', 'мех': 'мех'}

# предложение Z3403 (калибровка на 67 — этап II): минимальное «зерно» плитки (σL внутри плитки), при котором фактура класса считается видимой
ZERNO_MIN = {'рогожа': 1.5, 'букле': 1.5, 'велюр': 0.5, 'шенилл': 1.0, 'экокожа': 0.3, 'мех': 1.0}
ZERNO_SLABO = 0.5  # ниже — не видна совсем (для остальных классов)

# подтверждение класса по тегам/названию (теги источника ambientCG/Poly Haven); мех, вельвет, флис, махра, жоржет, трикотаж — НЕ велюр/букле/рогожа
PODTVERZHDAYUT = {
    'велюр': ('velvet', 'velour', 'velveteen', 'microsuede'),
    'букле': ('boucle', 'bouclé', 'looped'),
    'рогожа': ('weave', 'woven', 'linen', 'burlap', 'hessian', 'canvas', 'tweed', 'herringbone', 'hopsack'),
    'шенилл': ('chenille',),
    'мех': ('fur', 'teddy', 'shaggy', 'sherpa'),   # Z3473: единственный тип меха в библиотеке — «тедди» (короткий); длинного меха нет
}
PROTIV = ('towel', 'dish', 'fleece', 'jersey', 'knit', 'fur', 'terry', 'georgette', 'crepe', 'gauze', 'corduroy', 'neoprene', 'scuba', 'teddy', 'shaggy')
KOZHA = ('leather', 'pleather', 'vinyl', 'faux leather', 'leatherette')

# классы, у которых образец из готовой библиотеки (не построенный кодом) идёт первым (слово ведущего №2, Z3473 ❓12)
PREDPOCHTENIE_BIBLIOTECHNOGO = ('велюр',)
GENERIROVANO = 'sgenerirovano'   # начало поля biblioteka у образцов, построенных кодом (generator_tkani)

# порода по тегам/названию; порядок важен
PORODY = (('oak', 'дуб'), ('walnut', 'орех'), ('pine', 'сосна'), ('ash', 'ясень'), ('birch', 'берёза'), ('beech', 'бук'), ('cherry', 'вишня'),
          ('maple', 'клён'), ('teak', 'тик'), ('mahogany', 'красное дерево'), ('bamboo', 'бамбук'), ('plywood', 'фанера'), ('larch', 'лиственница'))
# дерево не для мебели / окрашено / повреждено (R16, «окрашенную поверхность»)
NE_MEBEL = ('bark', 'mossy', 'moss', 'painted', 'damaged', 'rotten', 'burnt', 'charred', 'wet', 'forest', 'shed')
IZNOS = ('weathered', 'worn', 'scratched')  # состаренное дерево: для мебели бывает нужно — решает глаз, не карантин
DEREVO_SIGMA_MIN = 1.0  # R17: σL ниже — волокно не видно

TOL_MASSHTAB = 0.15  # ±15 % к физическому размеру (Астра §R09)


class NetObraztsa(Exception):
    """Образца нужного класса/породы со статусом GODEN нет, а явного решения на замену не дано."""


def klass(x):
    k = SINONIMY.get(str(x).strip().lower())
    if k is None:
        raise ValueError('неизвестный класс: %r' % (x,))
    return k


def _tekst(teg, nazvanie=''):
    return ' '.join(list(teg or []) + [nazvanie or '']).lower()


def klass_podtverzhden(kl, teg, nazvanie=''):
    """(да/нет/нет_данных, причина). Для 'гладкая' проверки нет; для 'экокожа' — только кандидаты (решает человек)."""
    t = _tekst(teg, nazvanie)
    if kl == 'гладкая':
        return 'да', ''
    if kl == 'экокожа':
        return 'нет_данных', 'по тегам кожа/экокожа не различить — решение человека'
    ok = PODTVERZHDAYUT.get(kl, ())
    protiv = [w for w in PROTIV if w not in ok]   # слово, подтверждающее свой класс (fur у меха), не отрицает его
    if any(w in t for w in protiv):
        w = next(w for w in protiv if w in t)
        return 'нет', 'теги говорят о другом материале: «%s»' % w
    if any(w in t for w in ok):
        return 'да', ''
    return 'нет', 'в тегах нет слова класса (%s)' % '/'.join(ok)


def masshtab(razmer_sm, tile_mm_v_kode=None):
    """Физический размер плитки. razmer_sm = [w, h] в см или None/[0,0]. Возвращает словарь; «неизвестен» → status 'ne_ukazan'."""
    r = [float(v or 0) for v in (razmer_sm or [])]   # нули не выбрасываем: [30, 0] — размер указан наполовину, значит неизвестен
    if not r or min(r) <= 0:
        return {'sm': None, 'status': 'ne_ukazan', 'otnoshenie_k_kodu': None}
    sm = round(sum(r) / len(r), 2)
    otn = round(sm * 10.0 / tile_mm_v_kode, 3) if tile_mm_v_kode else None
    return {'sm': sm, 'status': 'izvesten', 'otnoshenie_k_kodu': otn}


def faktura_vidna(kl, zerno):
    if zerno is None:
        return 'net_izmereniya'
    mn = ZERNO_MIN.get(kl, ZERNO_SLABO)
    return 'vidna' if zerno >= mn else 'ne_vidna'


def status_tkani(kl, klass_ok, krupnyj, vidna, mash):
    """Один статус образца ткани; порядок приоритета: класс → крупный рисунок → фактура → масштаб."""
    if kl == 'экокожа':
        return 'ZHDET_RESHENIE'
    if kl != 'гладкая' and klass_ok == 'нет':
        return 'KLASS_NE_PODTVERZHDEN'
    if krupnyj:
        return 'KRUPNYJ_RISUNOK'
    if kl != 'гладкая' and vidna != 'vidna':
        return 'FAKTURA_NE_VIDNA'
    if mash['status'] != 'izvesten':
        return 'UNKNOWN_MASSHTAB'
    return 'GODEN'


def poroda(teg, nazvanie=''):
    slova = set(re.split(r'[^a-zа-я]+', _tekst(teg, nazvanie)))
    for en, ru in PORODY:
        if en in slova:
            return ru
    return 'неизвестна'


def status_dereva(pometka, sig, teg, nazvanie, mash):
    """pometka — строка из таблицы p10 («однотон», «полосы без волокон», «серая», совмещённые через запятую)."""
    p = (pometka or '').lower()
    slova = set(re.split(r'[^a-zа-я]+', _tekst(teg, nazvanie)))
    if 'однотон' in p:
        return 'KARANTIN_ODNOTON'
    if 'полосы без волокон' in p:
        return 'KARANTIN_POLOSY'
    if slova & set(NE_MEBEL):
        return 'KARANTIN_NE_MEBEL'
    if sig is not None and sig < DEREVO_SIGMA_MIN:
        return 'FAKTURA_NE_VIDNA'
    if 'сер' in p:
        return 'PROVERIT_SERYJ'
    if slova & set(IZNOS):
        return 'PROVERIT_IZNOSHEN'
    if mash['status'] != 'izvesten':
        return 'UNKNOWN_MASSHTAB'
    return 'GODEN'


# ---------- выбор ----------
def _reshenie_ok(r):
    return isinstance(r, dict) and all(str(r.get(k) or '').strip() for k in ('kto', 'prichina')) and bool(r.get('razreshit'))


def _de(a, b):
    return math.sqrt(sum((x - y) ** 2 for x, y in zip(a, b)))


def vybrat(biblioteka, kategoriya, klass_ili_poroda, *, cvet_lab=None, reshenie=None):
    """kategoriya: 'tkan' | 'derevo'. klass_ili_poroda — класс ткани или порода дерева ('неизвестна' = любая годная, только если порода в паспорте детали не определена).
    Возвращает образец со статусом GODEN ТОЛЬКО этого класса/породы. Нет такого — NetObraztsa; другой класс/порода — только с reshenie={'kto','prichina','razreshit':<класс|порода>}."""
    if kategoriya not in ('tkan', 'derevo'):
        raise ValueError('kategoriya: tkan|derevo')
    pole = 'klass' if kategoriya == 'tkan' else 'poroda'
    zapros = klass(klass_ili_poroda) if kategoriya == 'tkan' else str(klass_ili_poroda).strip().lower()
    obr = [o for o in biblioteka['obrazcy'] if o['kategoriya'] == kategoriya]

    def goden(v):
        c = [o for o in obr if o[pole] == v and o['status'] == 'GODEN']
        if v == 'неизвестна' and kategoriya == 'derevo':
            c = [o for o in obr if o['status'] == 'GODEN']
        return c
    kand = goden(zapros)
    zamena = False
    if not kand:
        if _reshenie_ok(reshenie):
            v = klass(reshenie['razreshit']) if kategoriya == 'tkan' else str(reshenie['razreshit']).strip().lower()
            kand, zamena = goden(v), True
        if not kand:
            prichiny = {}
            for o in obr:
                if o[pole] == zapros:
                    prichiny[o['status']] = prichiny.get(o['status'], 0) + 1
            raise NetObraztsa('нет образца %s=%r со статусом GODEN (по статусам: %s)%s' % (
                pole, zapros, prichiny or 'образцов нет', '; решение на замену не дано или не годится' if reshenie is not None else ''))
    def _postroen(o):   # построенный кодом образец идёт после готового, но только у классов из PREDPOCHTENIE_BIBLIOTECHNOGO
        return int(kategoriya == 'tkan' and o.get('klass') in PREDPOCHTENIE_BIBLIOTECHNOGO and str(o.get('biblioteka') or '').startswith(GENERIROVANO))
    if cvet_lab is not None and kategoriya == 'tkan':
        kand = sorted(kand, key=lambda o: (_postroen(o), _de(o['cvet_lab_srednij'], cvet_lab) if o.get('cvet_lab_srednij') else 1e9, o['id']))
    else:
        kand = sorted(kand, key=lambda o: (_postroen(o), o['id']))
    return dict(kand[0], zamena=zamena)
