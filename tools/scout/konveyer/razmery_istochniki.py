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


_KROVAT = re.compile(r'^\s*(?:детская |двухъярусная )?кровать(?!\w)|/product/(?:detskaya-)?krovat(?![a-z])')


def krovat(*priznaki) -> bool:
    """Кровать по роли, названию или адресу товара (диван-кровать и «прикроватная» — нет). У кровати «Длина» — от изголовья до ног, то есть ГЛУБИНА;
    у дивана, стола, шкафа, кресла «Длина» — ширина (бок в бок). Проверено 13.12 по страницам divan.ru против ширины и глубины каталога."""
    return any(_KROVAT.search(str(p or '').lower()) for p in priznaki)


def _mera(x) -> float:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return 0.0
    return v if v > 0 else 0.0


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
