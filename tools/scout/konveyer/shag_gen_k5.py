"""Шаг «gen» конвейера 5 (T-20261213-k5): форма TRELLIS.2 (`shag_forma_k5`) + покраска Pixal3D графом владельца.

Покраска, поза, постановка и возврат в комнату — код к3 без правок (`shag_gen_k3`): форму кладём туда, где он берёт «уже посчитанную форму прогона»,
поэтому форму он сам не заказывает. Нет формы TRELLIS.2 — к3 не зовём (иначе он заказал бы Hunyuan).
Забраковать форму до покраски: `dop['k5_forma_brak'][номер]` = sha формы (≥ 12 знаков). Принять форму, которую не пропустили ворота позы, — как в к3:
`dop['k3_forma']` (поставленная форма с `.poza.json`) + `dop['k3_forma_godna']` (sha); причина директора — `dop['k5_godna_pochemu']`, идёт в числа шага."""
from __future__ import annotations

import os
import shutil

from tools.scout.konveyer import kodom as KD
from tools.scout.konveyer import kontrakt as K
from tools.scout.konveyer import shag_forma_k5 as F5
from tools.scout.konveyer import shag_gen_k3 as K3

FORMA_IZ = 'TRELLIS.2 (ComfyUI-Trellis2, ветка official, сетка после DecimateMesh)'


def _zabrakovana(tovar, kontekst, forma: str) -> bool:
    sha = str((K3._dop(kontekst).get('k5_forma_brak') or {}).get(tovar.nomer) or '').lower()
    return len(sha) >= 12 and K.sha_fayla(forma).startswith(sha)


def _poza_v2(kontekst) -> bool:
    """К5.2 P1: выключатель `rules/k5-2.json: poza_v2` (по умолчанию выкл.) или слово директора в `dop['k5_poza_v2']`. Включён — к3 ставит камеру через `poza_v2.pod_kameru_v2`."""
    from tools.scout.konveyer import poza_v2 as V2
    vkl = bool(K3._dop(kontekst).get('k5_poza_v2')) or bool(V2.pravila().get('poza_v2'))
    if vkl:
        if getattr(kontekst, 'dop', None) is None:
            kontekst.dop = {}
        kontekst.dop['k5_poza_v2'] = True
    return vkl


def vneshnij_vhod(tovar, kontekst):
    forma = F5.put_formy(tovar, kontekst)
    out = {**K3.vneshnij_vhod(tovar, kontekst), 'forma_t2': K.sha_fayla(forma) if os.path.isfile(forma) else 'net'}
    if _poza_v2(kontekst):
        out['poza_v2'] = 1                                                       # хеш входа готовых при выключенном — прежний (gen не поднимаем)
    if os.path.isfile(forma) and _zabrakovana(tovar, kontekst, forma):
        out['forma_brak'] = True
    return out


def _podlozhit(tovar, kontekst, forma: str) -> None:
    """Копия формы в кэш форм прогона, откуда к3 берёт готовую. Та же форма — файл не трогаем: по его времени к3 решает, переделывать ли позу."""
    dst = os.path.join(kontekst.papka_progona, 'k3-forma', K3._variant(tovar)[1], 'out-k5', tovar.nomer.replace(':', '_', 1) + '-t2.glb')
    if os.path.isfile(dst) and K.sha_fayla(dst) == K.sha_fayla(forma):
        return
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    shutil.copyfile(forma, dst)


def run_paket(tovary: list, kontekst: K.Kontekst) -> dict:
    """→ {номер: Rezultat} — тот же договор, что у к3."""
    rez, idut = {}, []
    _poza_v2(kontekst)
    for t in tovary:
        if getattr(t, 'papka', None) and KD.est(t):
            idut.append(t)
            continue
        forma = F5.put_formy(t, kontekst)
        if not os.path.isfile(forma):
            rez[t.nomer] = K.ne_provereno('gen к5: формы TRELLIS.2 нет — шаг forma_t2 не дал файла')
        elif _zabrakovana(t, kontekst, forma):
            rez[t.nomer] = K.Rezultat(status='ne_proshla', prichina='форма TRELLIS.2 забракована при приёмке (k5_forma_brak) — в покраску не идёт')
        else:
            _podlozhit(t, kontekst, forma)
            idut.append(t)
    if idut:
        novye = K3.run_paket(idut, kontekst)
        for nomer, r in novye.items():
            pochemu = (K3._dop(kontekst).get('k5_godna_pochemu') or {}).get(nomer)
            if pochemu:
                r.chisla = {**r.chisla, 'forma_godna': str(pochemu)}
            if (r.pasport or {}).get('gen'):
                r.pasport['gen'] = {**r.pasport['gen'], 'vetka': f'форма {FORMA_IZ}; ' + str(r.pasport['gen'].get('vetka') or '')}
        rez.update(novye)
    return rez


def run(tovar, kontekst):
    return run_paket([tovar], kontekst)[tovar.nomer]


bez_mashiny = KD.est
