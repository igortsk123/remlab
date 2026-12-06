"""Подтяжка НОВОГО плана второго прохода с защитой «хуже не станет» — точка `podtyazhka_fn` из `try_vtoroj_prohod` (T-20261205-30; решение директора 06.12: «новый план → подтяжка
с защитой → мерка В3 → reshit(нынешний готовый, новый после подтяжки)»). Включает ключ `podtyazhka_novogo` в `try-vtoroj-prohod.json` (умолчание false: ключ выкл — `vtoroj_kw` пуст,
шаг второго прохода идёт ровно как до этой задачи).

Что делает `fn(ctx, col2, res2, itog) -> (col2, res2)`; вызывается ПОСЛЕ повторной сборки (`peresobrat`: в ней `build_result` уже подтянул новый план своим шагом `podtyazhka_sten`
— вход шага лежит в `plan-clean.do-podtyazhki.json`, выход — `plan-clean.json`, журнал — `podtyazhka.json`) и ДО мерки В3 и решения:
  1. ДО = вход подтяжки, ПОСЛЕ = её выход. Нет входа / журнал не от этого выхода — подтяжка ничего не сделала, защищать нечего: `col2`, `res2` как пришли.
  2. `podtyazhka_posle.podtyanut_posle` (стены порознь, весь лист, финальная мера сайта): итог — ПОСЛЕ целиком, частичный или ДО целиком.
  3. Мера сайта = `overlay.json` того же полного пути, что даёт /try (`try_polnyj.schitat(mesto=(план, лист, привязка))`: привязку не ищем, берём данную) — `try_vtoroj_prohod.mesto`.
     Привязка — ТА ЖЕ, что у шагов сборки: после правок человека (шаг А: план × k) это `overlay/fit-ruki.json` с масштабом / k, не голый `fit.json` (`plan_ruki.fit_posle_pravok`;
     T-30 fix 2, проба №4 sochi: k = 0,956 — мерка шла по `fit.json`, стены «не на линии» 13 из 30 вместо 29 из 30).
  4. Выбранный план ставится на место раннера (`install`: `plan-clean.json`, `overlay.json`, `overlay/`, в т.ч. `walls.csv`) — мерка В3 нового берёт свежее наложение, не старое (до подтяжки).
  5. Повторная сборка с `ctx.podtyazhka_gotovaya = {'plan', 'zh', 'zashchita'}`: шаг `podtyazhka_sten` ничего не считает, а записывает выбранный план КАК СВОЙ ВЫХОД (иначе сборка идёт от копий
     `do-pravil`/`do-ruki` и затирает его). После сборки проверяем по журналу (`podtyazhka.json → zashchita.sha`), что шаг взял именно этот план, — нет: исключение. Журнал защиты —
     `<opus>/vtoroj-prohod/podtyazhka-posle.json`.
Рядом с планами замера кладётся замер первого прохода нового плана (`vtoroj-prohod/polnyj/ov-storozh.json`) — без него полный путь по данной привязке не считается (T-30 fix, живая проба sochi 06.12).
Любой сбой (мера не посчиталась, привязка по поиску формы вместо данной, нет замера первого прохода, привязка правок не сверяется с журналом, сборка не взяла выбранный план, файлы не читаются) —
исключение: шаг второго прохода НЕ заменяет (остаётся первый план) — отказ при сомнении."""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
DIR = 'vtoroj-prohod'
OUT = 'podtyazhka-posle'                    # <opus>/podtyazhka-posle/k<N>/ — полный путь по каждому замеренному плану
ZHURNAL = 'podtyazhka-posle.json'
BAK = 'plan-clean.do-podtyazhki.json'


def _pp():
    if str(HERE / 'etazhi') not in sys.path:
        sys.path.append(str(HERE / 'etazhi'))
    import podtyazhka_posle as PP
    return PP


def _prk():
    if str(HERE / 'etazhi') not in sys.path:
        sys.path.append(str(HERE / 'etazhi'))
    import plan_ruki as PRK
    return PRK


def _vt():
    import try_vtoroj_prohod as VT
    return VT


def _sha(plan) -> str:
    return hashlib.sha256(json.dumps(plan, sort_keys=True, ensure_ascii=False, default=float).encode('utf-8')).hexdigest()


def _load(p):
    return json.loads(Path(p).read_text(encoding='utf-8'))


def _atomic(p: Path, text: str) -> None:
    tmp = p.with_name('.' + p.name + '.tmp')
    tmp.write_text(text, encoding='utf-8')
    os.replace(tmp, p)


def vtoroj_kw(r: dict | None, peresobrat, **kw) -> dict:
    """Что добавить к вызову `try_vtoroj_prohod.step`: ключ `podtyazhka_novogo` выкл (или нет) — пусто, вызов как был; вкл — `{'podtyazhka_fn': fn}`."""
    if not isinstance(r, dict) or r.get('podtyazhka_novogo') is not True:
        return {}
    return {'podtyazhka_fn': sdelat(peresobrat, **kw)}


def sdelat(peresobrat, *, polnyj_fn=None, install_fn=None, rules=None):
    """Фабрика `podtyazhka_fn`. `polnyj_fn(ctx, plan_path=, out=, mesto=)` и `install_fn(opus, run, src=)` — по умолчанию `try_polnyj.schitat/install` (в тестах подменяются)."""
    def fn(ctx, col2, res2, itog):
        import cv2
        PP, VT = _pp(), _vt()
        pf, inf = polnyj_fn, install_fn
        if pf is None or inf is None:
            import try_polnyj as TP
            pf, inf = pf or TP.schitat, inf or TP.install
        opus = Path(ctx.opus)
        pc = Path(col2['plan'])
        bak, zp = pc.with_name(BAK), pc.with_name('podtyazhka.json')
        raw = pc.read_text(encoding='utf-8')
        try:
            tyanuli = bak.is_file() and _load(zp).get('vyhod_sha') == hashlib.sha256(raw.encode('utf-8')).hexdigest()
        except (OSError, ValueError, AttributeError):
            tyanuli = False
        if not tyanuli:
            _zhurnal(opus, {'reshenie': 'net_podtyazhki', 'prichina': 'вход подтяжки не найден или журнал не от этого плана — защищать нечего'})
            return col2, res2
        PRK = _prk()
        try:
            fp = PRK.fit_posle_pravok(col2.get('fit'), None, Path(ctx.wd) / PRK.RUKI_ZHURNAL)   # та же привязка, что у шагов сборки: после правок человека — fit-ruki.json (масштаб / k)
        except ValueError as e:
            raise RuntimeError('привязка нового плана после правок человека не сверилась: %s' % e) from e
        if not fp.is_file():
            raise RuntimeError('нет привязки нового плана')
        fpoisk = PRK.fit_poisk(fp)                                      # там же, где его пишет `podtyazhka_sten` — рядом с привязкой (overlay/), не рядом с планом (T-30 fix 3)
        sheet = getattr(ctx, 'sheet', None) or Path(ctx.wd) / 'sheet.png'
        g = cv2.imread(str(sheet), cv2.IMREAD_GRAYSCALE)
        if g is None:
            raise RuntimeError('лист не открылся: %s' % sheet)
        fit, fit_mera = _load(fp), fp
        if fpoisk.is_file() and _load(fpoisk).get('found') != 'ne_prinyat':
            g, fit, sheet, fit_mera = _po_poisku(opus, g, fp)           # подтяжка шла по найденному положению — и мерим по нему (T-30 fix 3+Б); нет файла или привязка не та — исключение = отказ
        plan_do, plan_posle = _load(bak), json.loads(raw)
        rab = opus / OUT
        rab.mkdir(parents=True, exist_ok=True)
        _polozhit_zamer_pervogo(opus, rab)                # «Ст» судит по замеру первого прохода ЭТОГО плана: полный путь по данной привязке ищет его рядом с планом, который мерим
        zamer: dict = {}                                # sha плана → {'out': папка полного пути, 'mera': {...}}

        def mera(plan):
            h = _sha(plan)
            if h not in zamer:
                k = 'k%d' % len(zamer)
                (rab / k).mkdir(exist_ok=True)
                p = rab / ('%s-plan.json' % k)
                _atomic(p, json.dumps(plan, ensure_ascii=False))
                e = pf(ctx, plan_path=p, out='%s/%s' % (OUT, k), mesto=(p, sheet, fit_mera))
                if e:
                    raise RuntimeError('мера сайта не посчиталась: %s' % str(e)[:150])
                m = VT.mesto(_load(rab / k / 'overlay.json'))
                zamer[h] = {'out': '%s/%s' % (OUT, k), 'mera': m}
            return zamer[h]['mera']

        itog_plan, zh = PP.podtyanut_posle(plan_do, plan_posle, g, fit, rules, mera_sajta=mera)
        zh['mera_sajta_zamery'] = {h[:12]: z['mera'] for h, z in zamer.items()}
        vybran = _sha(itog_plan)
        if vybran not in zamer:
            mera(itog_plan)                               # выбранный план ещё не мерили (например, итог совпал по значению, но не по объекту) — мерим: исключение = отказ
        src = zamer[vybran]['out']
        _zhurnal(opus, zh)
        inf(opus, Path(ctx.run), src=src)                 # выбранный план и ЕГО наложение — на место раннера
        vyhod_sha = hashlib.sha256(json.dumps(itog_plan, ensure_ascii=False).encode('utf-8')).hexdigest()
        # Явная передача: сборка идёт от копий do-pravil/do-ruki и перепишет plan-clean.json, поэтому `podtyazhka_sten` получает выбранный план как СВОЙ выход (а не молчит)
        setattr(ctx, 'podtyazhka_gotovaya', {'plan': itog_plan, 'zh': _load(zp), 'zashchita': {k: zh.get(k) for k in ('reshenie', 'prichina', 'vernuto') if k in zh}})
        try:
            col3, res3 = peresobrat()
        finally:
            with contextlib.suppress(AttributeError):
                delattr(ctx, 'podtyazhka_gotovaya')
        try:
            vzyat = _load(Path(col3['plan']).with_name('podtyazhka.json')).get('zashchita', {}).get('sha')
        except (OSError, ValueError, AttributeError, TypeError, KeyError):
            vzyat = None
        if vzyat != vyhod_sha:
            raise RuntimeError('сборка не взяла план, выбранный защитой (podtyazhka.json → zashchita.sha) — отказ при сомнении')
        return col3, res3
    return fn


def _po_poisku(opus: Path, g, fp: Path):
    """Подтяжка шага 1 шла по найденному положению (`fit-poisk.json` принят): защита меряет и тянет на ТОМ ЖЕ выправленном листе, что и шаг 1, а не на исходном с простой привязкой
    (T-30 fix 3+Б: s_FO31vwbW — простая мерка 0.60, по выправленному листу 0.99). Берём `list_plana.list_po_progonu` (лист `poisk-formy/list-poisk.png`, привязка `fit-g2.json`);
    нет выправленного листа / `fit-g2.json` / привязка выправленного листа не от этой привязки — RuntimeError (отказ при сомнении).
    → (лист, привязка выправленного листа dict, путь листа, путь fit-g2.json)."""
    _prk()                                                  # путь к etazhi/ в sys.path
    import list_plana as LP
    fitg2 = opus / 'poisk-formy' / 'fit-g2.json'
    try:
        r = LP.list_po_progonu(opus, g)
        fj, osn = _load(fitg2), _load(fp)
    except Exception as e:  # noqa: BLE001
        raise RuntimeError('подтяжка шла по положению поиска формы, а выправленный лист для мерки не собрался (%s: %s) — отказ при сомнении' % (type(e).__name__, e)) from e
    if not r.get('vypryamlen') or not r.get('put') or not Path(r['put']).is_file():
        raise RuntimeError('подтяжка шла по положению поиска формы, но выправленного листа poisk-formy/list-poisk.png нет или положение не от этой привязки — отказ при сомнении')
    if any(fj.get(k) != osn.get(k) or r['fit'].get(k) != osn.get(k) for k in LP.AFFINNYE):
        raise RuntimeError('привязка выправленного листа (poisk-formy/fit-g2.json) не от привязки нового плана — отказ при сомнении')
    return r['g'], r['fit'], Path(r['put']), fitg2


def _polozhit_zamer_pervogo(opus: Path, rab: Path) -> None:
    """Полный путь по данной привязке (`try_polnyj.schitat(mesto=…)`) берёт замер первого прохода («Ст» — форма, совет 235 § 2) из `ov-storozh.json` РЯДОМ с мерным планом
    (`try_polnyj.zamer_pervogo`). Наши планы замера лежат в `rab` — кладём туда замер первого прохода НОВОГО плана: `<opus>/vtoroj-prohod/polnyj/ov-storozh.json`
    (его пишет полный путь второго прохода). Нет файла или он не читается — исключение: отказ при сомнении (до дорогого счёта; старый план остаётся)."""
    import try_polnyj as TP
    src = opus / DIR / 'polnyj' / TP.OV_STOROZHA
    try:
        txt = src.read_text(encoding='utf-8')
        if not isinstance(json.loads(txt), dict):
            raise ValueError('не словарь')
    except (OSError, ValueError) as e:
        raise RuntimeError('нет замера первого прохода нового плана (%s/polnyj/%s): %s' % (DIR, TP.OV_STOROZHA, e)) from e
    _atomic(rab / TP.OV_STOROZHA, txt)


def _zhurnal(opus: Path, zh: dict) -> None:
    with contextlib.suppress(OSError):
        (opus / DIR).mkdir(parents=True, exist_ok=True)
        _atomic(opus / DIR / ZHURNAL, json.dumps(zh, ensure_ascii=False, indent=1, default=float))
