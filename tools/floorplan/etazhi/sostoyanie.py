"""Единый загрузчик согласованного состояния задания /try (T-20261206-15, уборка /try, владелец TG 3655/3663; план Astra `uborka-astra/otvet-1.md` шаги 1–2).

ЗАЧЕМ. План, лист, привязка и замер лежали в разных файлах, и каждый потребитель выбирал их по-своему (`plan_ruki.fit_posle_pravok`, `list_plana.list_po_progonu`, `kadr_proverki.itog_fit`), а замер (`overlay.json`,
`overlay/walls.csv`) считался своим по одному только факту, что файл есть — даже если его посчитали для ДРУГОГО плана, листа или привязки (kazan-14137580: `walls.csv` от 06:49, план после пластилина от 09:36 —
стены «на линии» из прежнего плана). Здесь одно место, где это решается.

ВХОД — папка итога `opus/` (в ней `plan-clean.json` или `plan.json`, `overlay.json`, `overlay/{fit-ruki,fit,fit-poisk}.json`, `overlay/walls.csv`, `poisk-formy/{list-poisk.png,fit-g2.json}`) и, по желанию, исходный лист.

    zagruzit(opus, list_ishodnyj=None, zhurnal=None, plan_imya=None) → Sostoyanie
        .plan / .plan_put / .plan_hesh        план (после правок: `plan-clean.json`, иначе `plan.json`)
        .fit / .fit_put / .fit_imya / .fit_hesh   привязка ИТОГА (`fit-ruki.json`, иначе `fit.json`); с `zhurnal` — fit-ruki проверяется на согласие с журналом правок, иначе ValueError (как раньше в plan_ruki)
        .poisk / .poisk_prinyat               `fit-poisk.json` и принят ли он этой привязкой (тот же отбор, что у страницы)
        .list_put / .list_hesh / .list_vypryamlen   лист плана: выправленный `poisk-formy/list-poisk.png` (поиск принят), иначе исходный (`list_ishodnyj`)
        .fit_lista                            привязка на листе плана: `poisk-formy/fit-g2.json` (если её affine-поля те же), иначе .fit
        .zamer                                Zamer: .status 'izmereno'|'ne_izmereno', .prichina (строкой, если не измерено), .osnovanie 'hesh'|'vremya', .overlay (dict), .steny (список строк walls.csv)
    pechat(plan, list_, fit) → {'plan': sha, 'list': sha, 'fit': sha}   — что писатель замера кладёт в `overlay.json` под ключ `sostoyanie` (PECHAT); тогда принадлежность проверяется по ХЕШУ.
    hesh_plana(plan) / hesh_lista(put_ili_massiv) / hesh_privyazki(fit)    — хеши содержимого (план и привязка — по канону JSON, лист — по байтам файла/массива).
    fit_posle_pravok(fit, ruki, zhurnal) → Path    — привязка плана ПОСЛЕ правок человека (перенесено из plan_ruki; база починенной подгонки — из журнала, T-20261207-01).
    baza_pravok(fit_json, baza) → dict | None      — что писатель кладёт в журнал, когда правки считались от починенной привязки.
    fit_itoga(opus, zhurnal=None) → (fit, имя файла) | (None, None)    — привязка итога (перенесено из kadr_proverki.itog_fit).
    fit_poisk(fit) → Path;  poisk_ot_privyazki(fit, poisk) → bool    — где лежит fit-poisk.json и «он от этой привязки».

КОГДА ЗАМЕР СВОЙ (и почему так). 1) Если в `overlay.json` есть печать `sostoyanie` — сравниваются хеши плана, листа и привязки (те, что в печати есть): хеш не зависит от копирования папки и от разрешения времени файловой системы.
2) Печати нет (так пишут все писатели до T-16; на диске их тысячи) — ТОЛЬКО порядок времени изменения (mtime, нс): `overlay.json` и `walls.csv` не старше самого нового из входов (план, привязка итога, при принятом поиске — fit-poisk/fit-g2/list-poisk,
исходный лист). Порядок времени — единственное, что есть у старых папок, но он ломается копированием без `-p` (тогда причина «замер старше входа» — осторожная ложная тревога, а не молча чужие числа), поэтому хеш — основной путь, время — запасной,
и `osnovanie` в ответе говорит, каким из них решено. Каждый случай «не измерено» — с причиной: это НЕ ноль и НЕ «плохо», потребитель обязан отличать его от числа.
`walls.csv` проверяется по времени и при печати; кроме того (T-20261206-21, приёмка Astra 8 § 2) загрузчик читает то, что записал писатель замера (T-16): `overlay/zamer.json` с `ustarel: true` —
«не измерено», причина из файла; записанный хеш `walls.csv` (`walls_csv_sha256`) сверяется с файлом — другие байты или файла нет = «не измерено» (`_zamer_pisatelya`)."""
from __future__ import annotations

import csv
import hashlib
import json
import time
from dataclasses import dataclass, field
from pathlib import Path

FIT_RUKI = 'fit-ruki.json'
FIT = 'fit.json'
RUKI_ZHURNAL = 'ruki.json'                                 # <wd>/ruki.json — журнал правок человека (его пишет `try_etazhi.build_result`)
FIT_BAZA = 'fit_baza'                                      # ключ журнала правок: от какой привязки считали, если не от fit.json как есть (`baza_pravok`)
FIT_POISK = 'fit-poisk.json'
FIT_G2 = 'fit-g2.json'
LIST_POISK = 'list-poisk.png'
PLAN_IMENA = ('plan-clean.json', 'plan.json')
AFFINNYE = ('scale_px_per_unit_cm', 'shift_px', 'rot_deg', 'rot_center_cm', 'flipy')
POLYA_FIT = AFFINNYE + ('sheet_px',)                       # чем привязка однозначна: по этим полям считается её хеш (невязки пересчёта хеш не меняют)
PECHAT = 'sostoyanie'                                      # ключ печати в overlay.json


@dataclass
class Zamer:
    status: str = 'ne_izmereno'                            # 'izmereno' | 'ne_izmereno'
    prichina: str | None = None
    osnovanie: str | None = None                           # 'hesh' | 'vremya'
    overlay: dict | None = None
    steny: list | None = None
    put_overlay: Path | None = None
    put_walls: Path | None = None

    @property
    def izmereno(self) -> bool:
        return self.status == 'izmereno'


@dataclass
class Sostoyanie:
    opus: Path
    plan: dict | None = None
    plan_put: Path | None = None
    plan_hesh: str | None = None
    fit: dict | None = None
    fit_put: Path | None = None
    fit_imya: str | None = None
    fit_hesh: str | None = None
    poisk: dict | None = None
    poisk_prinyat: bool = False
    list_put: Path | None = None
    list_hesh: str | None = None
    list_vypryamlen: bool = False
    fit_lista: dict | None = None
    zamer: Zamer = field(default_factory=Zamer)


# --- мелочи ------------------------------------------------------------------------------------------------------------------------------------
def _json(p):
    """dict из json-файла или None (нет файла, не читается, не словарь)."""
    try:
        d = json.loads(Path(p).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None
    return d if isinstance(d, dict) else None


def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _kanon(o) -> bytes:
    return json.dumps(o, ensure_ascii=False, sort_keys=True, separators=(',', ':'), default=float).encode('utf-8')


def hesh_plana(plan: dict) -> str:
    return _sha(_kanon(plan))


def hesh_privyazki(fit: dict) -> str:
    return _sha(_kanon({k: fit.get(k) for k in POLYA_FIT}))


def hesh_lista(put_ili_massiv) -> str:
    """лист: путь к файлу — хеш его байт; массив (cv2/numpy) — хеш формы и байт массива. Одним и тем же способом считает писатель печати и проверка."""
    if hasattr(put_ili_massiv, 'tobytes'):
        a = put_ili_massiv
        return _sha(('%s|%s|' % (tuple(a.shape), a.dtype)).encode('utf-8') + a.tobytes())
    return _sha(Path(put_ili_massiv).read_bytes())


def _vremya(p: Path | None) -> str:
    return time.strftime('%d.%m %H:%M:%S', time.gmtime(p.stat().st_mtime)) + 'Z' if p and p.exists() else '—'


# --- привязка ---------------------------------------------------------------------------------------------------------------------------------
def fit_poisk(fit) -> Path:
    """ЕДИНСТВЕННОЕ место, где решается, ГДЕ лежит `fit-poisk.json` (найденное положение шага 1): рядом с привязкой плана (`overlay/`), как пишет его `try_etazhi.podtyazhka_sten` (T-30 fix 3).
    `fit` — любая привязка из `overlay/` (fit.json / fit-ruki.json)."""
    return Path(fit).with_name(FIT_POISK)


def poisk_ot_privyazki(fit, poisk) -> bool:
    """`fit-poisk.json` считался от ЭТОЙ привязки: масштаб, сдвиг, поворот, центр, отражение те же (иначе файл устарел). Тот же отбор, что у страницы (`plan_to_result.sheet_h`)."""
    return isinstance(fit, dict) and isinstance(poisk, dict) and all(poisk.get(k) == fit.get(k) for k in AFFINNYE)


def baza_pravok(fit_json, baza) -> dict | None:
    """Запись писателя в журнал правок (ключ `FIT_BAZA`): правки приложены НЕ к тому, что лежит в `overlay/fit.json`, — вырожденную подгонку починил `podgonka.proverit` в памяти
    (T-20261207-01, sterlitamak-12949932: fit.json 0,00083 px/см, починенная 0,27877). → {'iz': положение из fit.json, 'baza': положение, от которого считали} или None (то же самое положение —
    журнал без этого ключа, сверка прежняя: масштаб fit.json / k)."""
    if not isinstance(fit_json, dict) or not isinstance(baza, dict):
        return None
    iz, b = ({k: f.get(k) for k in AFFINNYE} for f in (fit_json, baza))
    return None if iz == b else {'iz': iz, 'baza': b}


def fit_posle_pravok(fit, ruki: dict | None = None, zhurnal=None) -> Path:
    """ЕДИНСТВЕННОЕ место, где решается, по какой привязке мерить и тянуть план ПОСЛЕ правок человека (T-30, проба №4 sochi 06.12). Шаг А (`primenit`) умножает план на k и делит
    масштаб привязки на k — получается `overlay/fit-ruki.json`; голый `overlay/fit.json` подходит только плану ДО шага А. Все, кто меряет или тянет план по листу
    (толщина, проёмы, окна, подтяжка стен, защита подтяжки нового плана второго прохода), берут привязку отсюда (через `plan_ruki.fit_posle_pravok`).
    fit — `col['fit']` (привязка до правок, может не быть → `Path('')`); ruki — результат `try_etazhi.plan_po_rukam` этой же сборки: есть — его `fit` (как в сборке);
    нет (зовут уже после сборки) и дан zhurnal (`<wd>/ruki.json`) — `fit-ruki.json` рядом с fit, но только если он СОГЛАСОВАН с журналом: масштаб = масштаб fit / k журнала
    (иначе чужой или остаток прежнего прохода → ValueError, отказ при сомнении). Нет ни `fit-ruki.json`, ни журнала — сама fit.
    В журнале есть `fit_baza` (`baza_pravok`: правки считались от ПОЧИНЕННОЙ привязки, T-20261207-01) — ожидаемое берётся от неё: fit.json обязан быть тем самым, от которого чинили (`iz`);
    `fit-ruki.json` обязан быть, с масштабом базы / k и её же сдвигом, поворотом, центром и отражением. Что-то не так — тоже ValueError."""
    if ruki and ruki.get('fit'):
        return Path(ruki['fit'])
    if not fit:
        return Path('')
    fp = Path(fit)
    if ruki is not None or zhurnal is None:
        return fp
    fr = fp.with_name(FIT_RUKI)
    if not fr.is_file():
        if (_json(zhurnal) or {}).get(FIT_BAZA) is not None:      # журнал говорит о починенной привязке, а файла с ней нет — голый fit.json тут заведомо не тот
            raise ValueError('fit-ruki.json не сверить с журналом правок человека: файла нет, а правки считались от починенной привязки')
        return fp
    try:
        zh = json.loads(Path(zhurnal).read_text(encoding='utf-8'))
        k = float(zh.get('k') or 1.0)
        ishodnaya = json.loads(fp.read_text(encoding='utf-8'))
        posle = json.loads(fr.read_text(encoding='utf-8'))
        zb = zh.get(FIT_BAZA)
        s0 = float((ishodnaya if zb is None else zb['baza'])['scale_px_per_unit_cm'])
        s1 = float(posle['scale_px_per_unit_cm'])
        chuzhie = [] if zb is None else (['fit.json: %s' % n for n in AFFINNYE if ishodnaya.get(n) != zb['iz'].get(n)]
                                         + [n for n in AFFINNYE if n != 'scale_px_per_unit_cm' and posle.get(n) != zb['baza'].get(n)])
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        raise ValueError('fit-ruki.json не сверить с журналом правок человека (%s: %s)' % (type(e).__name__, e)) from e
    if chuzhie:
        raise ValueError('fit-ruki.json не от этих правок человека: с починенной привязкой из журнала расходятся %s' % ', '.join(chuzhie))
    if not (k > 0 and abs(s1 - s0 / k) <= 2e-6 + 1e-4 * abs(s1)):
        raise ValueError('fit-ruki.json не от этих правок человека: масштаб %g, ожидался %g (k = %g)' % (s1, s0 / k if k > 0 else float('nan'), k))
    return fr


def fit_itoga(opus, zhurnal=None):
    """Привязка итога так же, как у сайта (`try_etazhi.to_result` кладёт в result.json `overlay/fit-ruki.json` — привязку после правок человека): → (fit, имя файла) или (None, None).
    `fit-ruki.json` есть и читается — он; иначе `fit.json`; нет обоих (или не читаются) — (None, None). Дан `zhurnal` — `fit-ruki.json` сперва сверяется с журналом (`fit_posle_pravok`: чужой — ValueError)."""
    ov = Path(opus) / 'overlay'
    if zhurnal is not None and (ov / FIT).is_file():
        fp = fit_posle_pravok(ov / FIT, None, zhurnal)
        d = _json(fp)
        if d is not None:
            return d, fp.name
    for name in (FIT_RUKI, FIT):
        d = _json(ov / name)
        if d is not None:
            return d, name
    return None, None


def fit_na_holste(fit: dict, holst: dict | None) -> dict:
    """привязка на выправленном листе с расширенным холстом (T-20261207-04): сдвиг и `sheet_px` — холста, прежние — в `fit['holst']`; холста нет — `fit` как есть."""
    if not holst:
        return fit
    dx, dy = holst['sdvig']
    tx, ty = fit['shift_px']
    return dict(fit, shift_px=[tx + dx, ty + dy], sheet_px=list(holst['px']), holst={'sdvig': [dx, dy], 'shift_px': [tx, ty], 'sheet_px': fit.get('sheet_px')})


def bez_holsta(fit):
    """обратное к `fit_na_holste`: поля, по которым привязку выправленного листа сверяют с привязкой итога. Сдвиг не сходится с записанным холстом — `fit` как есть (сверка откажет)."""
    h = fit.get('holst') if isinstance(fit, dict) else None
    if not isinstance(h, dict):
        return fit
    try:
        if any(abs(float(fit['shift_px'][i]) - float(h['shift_px'][i]) - float(h['sdvig'][i])) > 1e-6 for i in (0, 1)):
            return fit
    except (KeyError, IndexError, TypeError, ValueError):
        return fit
    out = {k: v for k, v in fit.items() if k != 'holst'}
    out['shift_px'] = list(h['shift_px'])
    if h.get('sheet_px') is None:
        out.pop('sheet_px', None)
    else:
        out['sheet_px'] = list(h['sheet_px'])
    return out


def fit_lista_poiska(opus, fit: dict) -> dict:
    """привязка на ВЫПРАВЛЕННОМ листе: `poisk-formy/fit-g2.json`, если её affine-поля (без сдвига холста) те же, что у привязки итога, и холст тот же, что в `overlay/fit-poisk.json`;
    иначе сама привязка — со сдвигом холста из fit-poisk, если он там есть."""
    g2 = _json(Path(opus) / 'poisk-formy' / FIT_G2)
    poisk = _json(Path(opus) / 'overlay' / FIT_POISK)
    est = poisk is not None and poisk_ot_privyazki(fit, poisk)
    holst = poisk.get('holst') if est else None
    if (g2 is None or any(bez_holsta(g2).get(k) != fit.get(k) for k in AFFINNYE)
            or (est and (g2.get('holst') or {}).get('sdvig') != (holst or {}).get('sdvig'))):
        return fit_na_holste(dict(fit), holst)
    return g2


# --- загрузчик --------------------------------------------------------------------------------------------------------------------------------
def zagruzit(opus, list_ishodnyj=None, zhurnal=None, plan_imya: str | None = None) -> Sostoyanie:
    """См. шапку модуля. `list_ishodnyj` — путь к исходному листу (или массив): нужен для хеша и времени листа, когда поиск формы не принят. Ничего не пишет, кроме чтения."""
    opus = Path(opus)
    S = Sostoyanie(opus=opus)
    for name in ((plan_imya,) if plan_imya else PLAN_IMENA):
        d = _json(opus / name)
        if d is not None:
            S.plan, S.plan_put, S.plan_hesh = d, opus / name, hesh_plana(d)
            break
    S.fit, S.fit_imya = fit_itoga(opus, zhurnal)
    if S.fit is not None:
        S.fit_put = opus / 'overlay' / S.fit_imya
        S.fit_hesh = hesh_privyazki(S.fit)
        S.poisk = _json(opus / 'overlay' / FIT_POISK)
        S.poisk_prinyat = poisk_ot_privyazki(S.fit, S.poisk) and S.poisk.get('found') != 'ne_prinyat' and bool(S.poisk.get('gomografiya'))
        S.fit_lista = S.fit
        lp = opus / 'poisk-formy' / LIST_POISK
        if S.poisk_prinyat:
            S.list_vypryamlen = True
            S.fit_lista = fit_lista_poiska(opus, S.fit)
            if lp.is_file():
                S.list_put, S.list_hesh = lp, hesh_lista(lp)
    if S.list_put is None and not S.list_vypryamlen and list_ishodnyj is not None:     # поиск принят, а выправленного файла нет — хеш листа не определить (не подставляем исходный)
        S.list_put = None if hasattr(list_ishodnyj, 'tobytes') else Path(list_ishodnyj)
        S.list_hesh = hesh_lista(list_ishodnyj) if (hasattr(list_ishodnyj, 'tobytes') or Path(list_ishodnyj).is_file()) else None
    S.zamer = _zamer(S, list_ishodnyj)
    return S


def pechat(plan: dict, list_, fit: dict) -> dict:
    """что писатель замера кладёт в `overlay.json` под ключом PECHAT: хеши ТЕХ плана, листа и привязки, по которым считал (`list_` — путь к файлу листа плана или массив)."""
    return {'plan': hesh_plana(plan), 'list': hesh_lista(list_), 'fit': hesh_privyazki(fit)}


def _zamer_pisatelya(opus: Path, ov: dict, w_p: Path, plan_put: Path | None = None) -> str | None:
    """Что про замер говорит его писатель (`try_etazhi.nalozhenie_poisk`, T-20261206-16): `overlay/zamer.json` и `overlay.json['zamer']`. → причина «не измерено» или None.
    1) `overlay/zamer.json` есть, но не читается — не измерено (доказать, что замер свой и свежий, нечем).
    2) `ustarel: true` (в `zamer.json` или в `overlay.json['zamer']`) — писатель сам пометил, что перемер не вышел и файлы замера прежние (от плана ДО подтяжки): причина — из файла.
    3) метаданные противоречат: один из двух файлов есть, другого нет, или общие поля (хеши плана, листа, привязки, walls.csv) расходятся — комплект смешан (обрыв установки, потеря файла).
    4) `walls.csv` нет — не измерено ВСЕГДА (и без записанного хеша: стен замера нет). Записан хеш (`walls_csv_sha256`) — файл обязан совпасть (подменили/дописали после замера; классы стен — вход В3).
    5) записан хеш плана (`plan_sha256`) — текущий план (`plan-clean.json`/`plan.json`) обязан совпасть: замер от плана, которого уже нет.
    Это отказ ТОЛЬКО по несовпадению с тем, что есть сейчас: целиком восстановленное прежнее согласованное состояние (те же план, лист, привязка, walls.csv и оба файла метаданных) проходит как свой замер.
    Хеши не записаны (старые папки без `zamer.json`) — проверок 3 и 5 нет, остаётся порядок времени."""
    zp = opus / 'overlay' / 'zamer.json'
    zj = None
    if zp.is_file():
        zj = _json(zp)
        if zj is None:
            return 'overlay/zamer.json не читается — не доказано, что замер свой и свежий'
    zo = ov.get('zamer') if isinstance(ov.get('zamer'), dict) else None
    for istochnik, z in (('overlay/zamer.json', zj), ('overlay.json[zamer]', zo)):
        if z and z.get('ustarel') is True:
            return 'замер помечен устаревшим (%s): %s' % (istochnik, z.get('prichina') or z.get('ustarel_prichina') or 'причина не записана')
    if (zj is None) != (zo is None):             # писатель кладёт оба (zamer.json — раньше, overlay.json — последним): один без другого — обрыв установки или потеря файла
        return 'комплект замера смешан: %s есть, а %s нет' % (('overlay/zamer.json', 'overlay.json[zamer]') if zo is None else ('overlay.json[zamer]', 'overlay/zamer.json'))
    if zj is not None and zo is not None:
        raznye = sorted(k for k in set(zj) & set(zo) if zj[k] != zo[k])
        if raznye:
            return 'комплект замера смешан: overlay/zamer.json и overlay.json[zamer] расходятся в полях %s' % ', '.join(raznye)
    zapisano = next((z['walls_csv_sha256'] for z in (zj, zo) if z and z.get('walls_csv_sha256')), None)
    if not w_p.is_file():                        # без walls.csv стен замера нет — «измерено» нельзя и без записанного хеша (приёмка Astra, 06.12)
        return 'overlay/walls.csv нет%s — стены замера не прочесть' % (', а хеш записан писателем замера (%s…)' % str(zapisano)[:10] if zapisano else '')
    if zapisano:
        try:
            fakt = _sha(w_p.read_bytes())
        except OSError:
            return 'overlay/walls.csv не читается'
        if fakt != zapisano:
            return 'overlay/walls.csv не тот, что писал замер: хеш на диске %s… ≠ записанный %s… (подменён или изменён после замера)' % (fakt[:10], str(zapisano)[:10])
    plan_zamera = next((z['plan_sha256'] for z in (zj, zo) if z and z.get('plan_sha256')), None)
    if plan_zamera and plan_put is not None and plan_put.is_file() and _sha(plan_put.read_bytes()) != plan_zamera:
        return 'замер от другого плана: хеш %s сейчас %s… ≠ записанный писателем %s…' % (plan_put.name, _sha(plan_put.read_bytes())[:10], str(plan_zamera)[:10])
    return None


def _zamer(S: Sostoyanie, list_ishodnyj) -> Zamer:
    opus = S.opus
    ov_p, w_p = opus / 'overlay.json', opus / 'overlay' / 'walls.csv'
    if not ov_p.is_file():
        return Zamer(prichina='нет overlay.json — замера нет')
    ov = _json(ov_p)
    if ov is None:
        return Zamer(prichina='overlay.json не читается')
    if S.plan is None:
        return Zamer(prichina='нет плана (%s) — замер не к чему отнести' % ' / '.join(PLAN_IMENA))
    if S.fit is None:
        return Zamer(prichina='нет привязки (overlay/fit-ruki.json, overlay/fit.json) — замер не к чему отнести')
    steny = None
    if w_p.is_file():
        try:
            steny = list(csv.DictReader(w_p.open(encoding='utf-8')))
        except (OSError, ValueError, csv.Error):
            return Zamer(prichina='overlay/walls.csv не читается')
    why = _zamer_pisatelya(opus, ov, w_p, S.plan_put)
    if why:
        return Zamer(prichina=why)
    Z = Zamer(overlay=ov, steny=steny, put_overlay=ov_p, put_walls=w_p if w_p.is_file() else None)
    pe = ov.get(PECHAT)
    if isinstance(pe, dict) and pe:
        Z.osnovanie = 'hesh'
        h_lista_fit = hesh_privyazki(S.fit_lista) if (S.poisk_prinyat and S.fit_lista) else None     # T-18-fix3 (Astra 10): при поиске замер шёл по fit-g2.json — печать `fit_zamera` обязана быть хешем привязки листа, которую отдаёт загрузчик
        sravn = (('план', 'plan', S.plan_hesh), ('привязка', 'fit', S.fit_hesh), ('привязка листа поиска', 'fit_zamera', h_lista_fit), ('лист', 'list', S.list_hesh))      # сперва то, что точно определено; лист — последним (при другой привязке поиск мог не приняться)
        for imya, k, tek in sravn:
            if pe.get(k) is None:
                continue
            if tek is None:
                Z.prichina = 'замер с печатью %s, но %s сейчас не определить (нет входа) — не доказано, что замер от него' % (PECHAT, imya)
                break
            if pe.get(k) != tek:
                Z.prichina = 'замер от другого входа: %s в печати %s… ≠ сейчас %s…' % (imya, str(pe.get(k))[:10], tek[:10])
                break
        vhody = [S.plan_put]               # walls.csv печати не имеет — её возраст против плана проверяется всегда
    else:
        Z.osnovanie = 'vremya'
        vhody = [S.plan_put, S.fit_put]
        if S.poisk_prinyat:
            vhody += [opus / 'overlay' / FIT_POISK, opus / 'poisk-formy' / FIT_G2, opus / 'poisk-formy' / LIST_POISK]
        if list_ishodnyj is not None and not hasattr(list_ishodnyj, 'tobytes'):
            vhody.append(Path(list_ishodnyj))
    if Z.prichina is None:
        vhody = [p for p in vhody if p is not None and p.exists()]
        novyj = max(vhody, key=lambda p: p.stat().st_mtime_ns) if vhody else None
        zamery = [p for p in (ov_p, w_p) if p.exists()] if Z.osnovanie == 'vremya' else ([w_p] if w_p.exists() else [])
        for zp in zamery:
            if novyj is not None and zp.stat().st_mtime_ns < novyj.stat().st_mtime_ns:
                Z.prichina = 'замер старше входа: %s (%s) старше %s (%s) — посчитан не по нему' % (zp.name, _vremya(zp), novyj.name, _vremya(novyj))
                break
    if Z.prichina is not None:
        return Zamer(prichina=Z.prichina, osnovanie=Z.osnovanie)
    Z.status = 'izmereno'
    return Z
