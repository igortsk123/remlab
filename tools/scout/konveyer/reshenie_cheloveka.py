"""Решение человека («годен» / «брак» директора или владельца) о КОНКРЕТНОЙ модели — для шагов конвейера (пересмотр 13.12, совет 5 § 1.2).

Источники и правила привязки те же, что у страницы конвейеров (`konvejery.json` → `itogi`, `stranica_konvejerov.py`): строка с `kto` директор|владелец и `itog`;
модель — по `sha_glb`, иначе по файлу `glb`, иначе по памяти страницы (`versii.json` → `privyazki`), иначе по списку `glb_iz`. О другой модели решение не переносится.
Та же модель с другими байтами метаданных — не другая: сравнивается и sha содержимого (`soderzhimoe` паспорта, `kontrakt.te_zhe`).
Последняя подходящая строка главнее. Только чтение.

Решение о ФОРМЕ отдельно от всего товара — поле `"forma": "годна"|"брак"` в той же строке (цвет ещё не решён: `"itog": "на проверке"`, `"forma": "годна"`).
`itog` «годен» годность формы включает. Им закрывается шаг «форма» для дорог (`o_forme`, `dorogi.dorogi`): вердикт из свободного `pochemu` не читается.

Пример (шаг формы):
    r = reshenie_cheloveka.naiti('k3', nomer, [glb_syroy, glb_gotovaya])
    if r and r['vid'] == 'ok':   # принят глазом: дальше к частям и цвету, с пометкой reshenie_cheloveka.pometka(r)
"""
import json
import os
import re

from . import stranica_konvejerov as SK


def klyuch_po_shagam(put_shagov: str) -> str:
    """`shagi.json` → 'k1', `shagi-k3.json` → 'k3'."""
    m = re.search(r'shagi-(k\d+)', os.path.basename(put_shagov or ''))
    return m.group(1) if m else 'k1'


def _sha(put: str) -> str:
    return SK.K.sha_fayla(put)[:12] if put and os.path.isfile(put) else ''


VYHODY_MODELI = ('glb_syroy', 'glb_forma', 'glb_postavlen', 'glb')   # выходы шагов с моделью этой формы: сырая, после формы и та, что на странице
FORMA_SLOVOM = {'годна': 'ok', 'брак': 'brak'}


def _nastrojka(put: str | None = None) -> dict:
    try:
        with open(put or SK.NASTROJKA, encoding='utf-8') as f:
            return SK.pometit_obshchie(json.load(f))
    except (OSError, ValueError):
        return {}


SNYATYE: dict = {}   # (ключ конвейера, номер) → [[sha12 модели, строка]]: снято дома (`snyat`); на узле Salad файлов решений нет, только это


def snyat(klyuch: str, nomer: str, nastrojka: str | None = None) -> list:
    """Все строки человека о товаре с уже найденной моделью каждой (`sha12`) — для задания на узел."""
    return [[metka, z] for metka, z in _s_metkoj(_nastrojka(nastrojka), klyuch, nomer) if metka]


def prinyat(klyuch: str, nomer: str, stroki: list) -> None:
    """На узле: решения об этом товаре — те, что сняты дома."""
    SNYATYE[(klyuch, nomer)] = [(str(metka), z) for metka, z in stroki]


def _stroki(n: dict, klyuch: str, nomer: str, shas: set):
    """Строки человека с `itog` об одной из моделей `shas` (sha12) — по порядку источников."""
    if not shas:
        return
    snyatye = SNYATYE.get((klyuch, nomer))
    for metka, z in _s_metkoj(n, klyuch, nomer) if snyatye is None else snyatye:
        if metka in shas:
            yield z


def _s_metkoj(n: dict, klyuch: str, nomer: str):
    """(sha12 модели, о которой строка; строка человека с `itog`) — по порядку источников."""
    k = next((x for x in n.get('konvejery') or [] if x.get('klyuch') == klyuch), None)
    if not k:
        return
    pamyat = SK.chitat_pamyat(os.path.expanduser(n.get('shtatnaya') or ''))
    privyazki = (pamyat.get('privyazki') or {}).get(klyuch) or {}
    for z, podskazka in SK.stroki_itogov(k):
        if z.get('nomer') != nomer or not z.get('itog') or not SK.chelovek(z):
            continue
        if z.get('sha_glb'):
            metka = str(z['sha_glb'])[:12]
        else:
            metka = (_sha(os.path.expanduser(z.get('glb') or '')) or privyazki.get(json.dumps(z, ensure_ascii=False, sort_keys=True))
                     or _sha(os.path.expanduser(podskazka or '')))
        yield metka, z


def _karta(puti: list[str]) -> dict:
    """`soderzhimoe` паспортов рядом с моделями плюс сами модели (свежий выход шага в паспорт ещё не записан)."""
    karta = {}
    for p in puti:
        if not p or not os.path.isfile(p):
            continue
        try:
            with open(os.path.join(os.path.dirname(p), 'pasport.json'), encoding='utf-8') as f:
                karta.update(json.load(f).get('soderzhimoe') or {})
        except (OSError, ValueError, AttributeError):
            pass
        karta[_sha(p)] = SK.K.sha_soderzhimogo(p)
    return karta


def naiti(klyuch: str, nomer: str, puti_glb: list[str], nastrojka: str | None = None) -> dict | None:
    """→ {'vid': 'ok'|'brak'|'proverka'|'?', 'kto', 'pochemu', 'stroka'} по последней строке человека об одной из этих моделей; None — человек о них не судил."""
    shas = {s for s in (_sha(p) for p in puti_glb or []) if s}
    if not shas:
        return None
    shas = SK.K.te_zhe(_karta(puti_glb), shas)
    itog = None
    for z in _stroki(_nastrojka(nastrojka), klyuch, nomer, shas):
        itog = {'vid': SK.ITOG_SLOVOM.get(z['itog'], '?'), 'kto': str(z['kto']).lower(), 'pochemu': z.get('pochemu') or '', 'stroka': z}
    return itog


def sudil(klyuch: str, pasport: dict, nomer: str, puti_glb=(), nastrojka: str | None = None) -> bool:
    """Сказал ли человек хоть что-то о любой модели этого товара (выходы из паспорта и свежие файлы). Такую модель программа не меняет: сменится sha — решение потеряется."""
    shas = {str(v[1])[:12] for z in pasport.get('shagi') or [] for a, v in (z.get('vyhod') or {}).items() if a in VYHODY_MODELI}
    shas |= {s for s in (_sha(p) for p in puti_glb) if s}
    if not shas:
        return False
    karta = {**(pasport.get('soderzhimoe') or {}), **_karta(list(puti_glb))}
    return any(True for _ in _stroki(_nastrojka(nastrojka), klyuch, nomer, SK.K.te_zhe(karta, shas)))


def o_forme(n: dict, klyuch: str, pasport: dict) -> str | None:
    """→ 'ok' | 'brak' | None: что человек решил о форме нынешней модели товара (по sha выходов из паспорта). «брак» всего товара без поля `forma`
    мог быть за цвет — он лишь снимает прежнее «годна»; «на проверке» без поля прежнее решение не трогает."""
    shas = {str(v[1])[:12] for z in pasport.get('shagi') or [] for a, v in (z.get('vyhod') or {}).items() if a in VYHODY_MODELI}
    shas = SK.K.te_zhe(pasport.get('soderzhimoe') or {}, shas)
    out = None
    for z in _stroki(n, klyuch, str(pasport.get('nomer') or ''), shas):
        if z.get('forma') in FORMA_SLOVOM:
            out = FORMA_SLOVOM[z['forma']]
        elif SK.ITOG_SLOVOM.get(z['itog']) == 'ok':
            out = 'ok'
        elif SK.ITOG_SLOVOM.get(z['itog']) == 'brak':
            out = None
    return out


def dlya_dorog(klyuch: str, n: dict | None = None):
    """Функция «паспорт → решение о форме» для `dorogi.dorogi`; `n` — настройка конвейеров (по умолчанию из файла)."""
    n = _nastrojka() if n is None else n
    return lambda pasport: o_forme(n, klyuch, pasport)


def pometka(r: dict) -> str:
    """Пометка в паспорт шага, когда товар идёт дальше по слову человека."""
    return f'принят глазом ({r["kto"]})' + (f': {r["pochemu"]}' if r.get('pochemu') else '')
