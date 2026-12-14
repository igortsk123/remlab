"""У КАЖДОГО БРАКА ЕСТЬ СТАТУС (директор 14.12, TG 2671): «в очереди переделки», «нечем: причина» или «держим: чьё слово». Без статуса товар забыт —
❗ числом в строке конвейера (обход берёт её хвост) и список `zabyto-kN.txt` рядом с `schet.txt`. 14.12: 42 бракованных товара пачек без переделки не
попали в очередь, и на странице это было видно только как обычный «брак».

«Нечем» по отказу шага выводится само — тем же правилом, что в петле переделки (`povtor.reshit`). Остальное — строки файлов `nastrojka['peredelka_status']`
(JSON построчно, поздняя строка о том же товаре главнее):
  {"konv": "k5", "nomer": "112923:…", "status": "v_ocheredi", "popytok": 1}           — стоит в очереди; действует, пока в паспорте столько же попыток
  {"konv": "k1", "nomer": "112923:…", "status": "nechem", "pochemu": "способ исчерпан"}
  {"konv": "k1", "nomer": "112923:…", "status": "derzhim", "kto": "директор", "pochemu": "платная перегенерация только по слову"}
"""
from __future__ import annotations

import json
from types import SimpleNamespace

from . import povtor as V

STATUSY = ('v_ocheredi', 'nechem', 'derzhim')


def chitat(puti: list[str]) -> dict:
    """→ {(конвейер, номер): строка}. Битая строка или файл — не статус: товар останется виден как забытый."""
    out = {}
    for put in puti:
        try:
            with open(put, encoding='utf-8') as f:
                stroki = f.read().splitlines()
        except (OSError, UnicodeDecodeError):
            print('статусы переделки не читаются:', put, flush=True)
            continue
        for s in stroki:
            try:
                z = json.loads(s)
            except ValueError:
                continue
            if isinstance(z, dict) and z.get('status') in STATUSY:
                out[(str(z.get('konv')), str(z.get('nomer')))] = z
    return out


def dejstvuet(z: dict, popytok: int) -> bool:
    if z['status'] == 'derzhim':
        return bool(str(z.get('kto') or '').strip())                   # «держим» без того, чьё слово, — отговорка
    if z['status'] == 'nechem':
        return bool(str(z.get('pochemu') or '').strip())
    return z.get('popytok') == popytok                                 # попытка прошла, а товар всё брак — прежняя очередь не в счёт


def zabytyj(pasport: dict | None, zapis: dict | None, peredelok: int = 0) -> str:
    """→ '' — статус есть; иначе чего не хватает. Зовётся только для бракованного товара. `peredelok` — счёт переделок товара по всем конвейерам."""
    if zapis and dejstvuet(zapis, len((pasport or {}).get('popytki') or [])):
        return ''
    if max(peredelok, V.peredelok(pasport or {})) >= V.MAX_PEREDELOK:
        return ''                                                       # брак окончательный (владелец TG 3586): переделывать больше нечего
    if not pasport or not V.pervyj_otkaz(pasport):
        return 'брак глазом или по постановке: нет строки «в очереди / нечем / держим»'
    r = V.reshit(pasport, SimpleNamespace(suho=False))
    return f'не пробовали «{r.rychag}» и в очереди не стоит' if r.reshenie == 'popytka' else ''     # иначе «нечем», причина — в r.prichina
