"""НЕДОСТАЮЩИЙ РАЗМЕР — где брать, по порядку (канва владельца, TG 5667; все конвейеры). Единственное место порядка: вход и шаг `put`.

  1. вторая таблица каталога (`room_catalog`);
  2. MCP divan.ru — по новому адресу товара, если старый пуст (`mcp_adres.py`);
  3. страница товара магазина (чертёж или строка «Габариты»), с адресом в источнике.
Заполняются только недостающие меры; уже известную меру не перебивают. Исключение — карточка неполная И спорит с источником, где есть все три меры
(в каталоге ширина лежит в поле глубины): тогда тройка берётся из этого источника целиком.
И одно число не считается дважды: источник дал ширину, равную «глубине» неполной карточки, а глубины не знает — это та же ширина, глубина неизвестна. Выдуманных и «типичных» значений здесь нет: не нашлось — мера остаётся пустой,
и напольный товар ждёт размера (`dimless.mozhno_bez_razmerov`). Страницу магазина читает `razmery_stranica.py` (вход `vhod_mcp`, З5): найденное кладётся в `dop["razmery_stranicy"]`; 404 и «цифр нет» — товар ждёт размера.
Без numpy и PIL: зовут шаги конвейера и тесты.
"""
from __future__ import annotations

import re

OSI = ('sh', 'g', 'v')
PORYADOK = (('razmery_vtoraya', 'вторая таблица каталога'), ('razmery_mcp', 'MCP divan.ru'), ('razmery_stranicy', 'страница товара магазина'))


# «кровать» отдельным словом (не «диван-кровать», не «прикроватная», не «под/на/в кровать»), матрас, наматрасник, топпер, основание; адрес divan.ru
_SPALNOE = re.compile(r'(?<![\w-])(?<!\bпод )(?<!\bна )(?<!\bв )(?<!диван )(?<!кресло )кровать(?!\w|-диван)'
                      r'|(?<![\w-])(?:матрас|наматрасник|топпер)(?!\w)|^(?:ортопедическое )?основание(?!\w)|основание (?:для )?кровати'
                      r'|/product/(?:detsk(?:aya|ij|ie)-)?(?:krovat|matras|namatrasnik|topper|osnovanie)(?![a-z])')
# кровать «лицом как диван»: спинка вдоль длинной стороны — у неё «Длина» остаётся шириной
_KAK_DIVAN = re.compile(r'(?<!\w)(?:тахт[аы]|кушетк[аи]|софа)(?!\w)|выдвижная (?:детская )?кровать|кровать выдвижная'
                        r'|/product/[a-z0-9-]*(?:tahta|kushetka|sofa-krovat|krovat-(?:detskaya-)?vydvizhnaya|vydvizhnaya-(?:detskaya-)?krovat)')


def krovat(rol, *zapas) -> bool:
    """Спальное место, у которого «Длина» — от изголовья до ног, то есть ГЛУБИНА: кровать, матрас, наматрасник, топпер, основание. Известная роль товара
    решает одна (набор «Кровать + тумба» с ролью «тумба» — не кровать); роли нет — по названию и адресу. Тахта, кушетка, выдвижная кровать, кровать-софа стоят длинной стороной по фасаду, как диван, — не сюда
    (13.12: у «Велди» перестановка давала расхождение пропорций 127 % против 75 %, у обычных кроватей — 2–16 % против 66–315 %)."""
    t = [str(p or '').strip().lower() for p in (rol, *zapas)]
    if any(_KAK_DIVAN.search(p) for p in t):
        return False
    return any(_SPALNOE.search(p) for p in (t[:1] if t[0] else t[1:]))


def _mera(x) -> float:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return 0.0
    return v if v > 0 else 0.0


def storony_krovati(rz: dict | None, verno: tuple) -> dict | None:
    """Кровать записана шире длины (Ш > Г), а вход говорит ровно обратное (те же два числа, Ш < Г) → исправленная копия `rz`; иначе None.
    Только в одну сторону: старый dop с переставленными сторонами уже исправленный паспорт назад не перевернёт."""
    sh, g = _mera((rz or {}).get('sh')), _mera((rz or {}).get('g'))
    if not (sh > g > 0 and (_mera(verno[0]), _mera(verno[1])) == (g, sh)):
        return None
    out = {**rz, 'sh': g, 'g': sh}
    ist = rz.get('istochnik')
    if isinstance(ist, dict):
        out['istochnik'] = {**ist, 'sh': ist.get('g', ist.get('sh')), 'g': ist.get('sh', ist.get('g'))}
    return out


def dobrat(rz: dict | None, nomer: str, dop: dict) -> dict:
    """→ копия `rz` с дозаполненными мерами; `istochnik` дозаполненных — по каждой мере. Нечего добавить — `rz` как есть."""
    rz = dict(rz or {})
    dobavleno = {}
    for klyuch, nazvanie in PORYADOK:
        z = (dop.get(klyuch) or {}).get(nomer) or {}
        nepolnaya = not all(_mera(rz.get(x)) for x in OSI)
        dubl = not _mera(rz.get('sh')) and not _mera(z.get('g')) and _mera(z.get('sh')) and _mera(rz.get('g')) == _mera(z.get('sh'))
        spor = nepolnaya and all(_mera(z.get(x)) for x in OSI) and any(_mera(rz.get(x)) and _mera(rz[x]) != _mera(z[x]) for x in OSI)
        for x in OSI:
            if (spor or not _mera(rz.get(x))) and _mera(z.get(x)):
                rz[x] = _mera(z[x])
                ist = z.get('istochnik')
                dobavleno[x] = str(ist.get(x) if isinstance(ist, dict) else ist or nazvanie)
        if dubl:
            rz['g'] = 0.0
            if isinstance(rz.get('istochnik'), dict):
                rz['istochnik'] = {x: v for x, v in rz['istochnik'].items() if x != 'g'}
    if dobavleno:
        bylo = rz.get('istochnik')
        rz['istochnik'] = {**(bylo if isinstance(bylo, dict) else {x: bylo for x in OSI if bylo and _mera(rz.get(x))}), **dobavleno}
    return rz


def vtoraya_tablica(nomera: list, db=None) -> dict:
    """Размеры из `room_catalog` (w_cm → sh, d_cm → g, h_cm → v). Сбой базы — исключением: «не прочитали» не равно «размера нет»."""
    spisok = [n for n in nomera if re.fullmatch(r'\d+:\d+', n)]
    if not spisok:
        return {}
    if db is None:
        import dimless as DL
        db = DL.db
    sql = "select shop_mid::text||':'||external_id::text, w_cm, d_cm, h_cm from room_catalog where shop_mid::text||':'||external_id::text in (" + ','.join(f"'{n}'" for n in spisok) + ')'
    return {r[0]: {x: _mera(v) for x, v in zip(OSI, r[1:4])} for r in db(sql)}
