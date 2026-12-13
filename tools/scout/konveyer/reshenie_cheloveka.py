"""Решение человека («годен» / «брак» директора или владельца) о КОНКРЕТНОЙ модели — для шагов конвейера (пересмотр 13.12, совет 5 § 1.2).

Источники и правила привязки те же, что у страницы конвейеров (`konvejery.json` → `itogi`, `stranica_konvejerov.py`): строка с `kto` директор|владелец и `itog`;
модель — по `sha_glb`, иначе по файлу `glb`, иначе по памяти страницы (`versii.json` → `privyazki`), иначе по списку `glb_iz`. О другой модели решение не переносится.
Последняя подходящая строка главнее. Только чтение.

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


def naiti(klyuch: str, nomer: str, puti_glb: list[str], nastrojka: str | None = None) -> dict | None:
    """→ {'vid': 'ok'|'brak'|'proverka'|'?', 'kto', 'pochemu', 'stroka'} по последней строке человека об одной из этих моделей; None — человек о них не судил."""
    shas = {s for s in (_sha(p) for p in puti_glb or []) if s}
    if not shas:
        return None
    try:
        with open(nastrojka or SK.NASTROJKA, encoding='utf-8') as f:
            n = json.load(f)
    except (OSError, ValueError):
        return None
    k = next((x for x in n.get('konvejery') or [] if x.get('klyuch') == klyuch), None)
    if not k:
        return None
    pamyat = SK.chitat_pamyat(os.path.expanduser(n.get('shtatnaya') or ''))
    privyazki = (pamyat.get('privyazki') or {}).get(klyuch) or {}
    itog = None
    for z, podskazka in SK.stroki_itogov(k):
        if z.get('nomer') != nomer or not z.get('itog') or not SK.chelovek(z):
            continue
        if z.get('sha_glb'):
            metka = str(z['sha_glb'])[:12]
        else:
            metka = (_sha(os.path.expanduser(z.get('glb') or '')) or privyazki.get(json.dumps(z, ensure_ascii=False, sort_keys=True))
                     or _sha(os.path.expanduser(podskazka or '')))
        if metka in shas:
            itog = {'vid': SK.ITOG_SLOVOM.get(z['itog'], '?'), 'kto': str(z['kto']).lower(), 'pochemu': z.get('pochemu') or '', 'stroka': z}
    return itog


def pometka(r: dict) -> str:
    """Пометка в паспорт шага, когда товар идёт дальше по слову человека."""
    return f'принят глазом ({r["kto"]})' + (f': {r["pochemu"]}' if r.get('pochemu') else '')
