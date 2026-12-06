"""T-20261206-22 часть Б: (5) страховка подтяжки нового плана во втором проходе /try; (6) счёт вторых проходов — только статистика (потолка в сутки нет, владелец TG 3713, 06.12).

СТРАХОВКА (совет 267 § 3, Astra otvet-2 п. 2: «сохранять и восстанавливать ВЕСЬ сырой кандидат; решение = показанный комплект»). Ключ `podtyazhka_strahovka` (умолчание ВЫКЛ). Сырой новый снимается целиком ДО подтяжки
(`<opus>`, `out/`, ярлык листа, `ruki.json`), `reshit` считается по сырому и по подтянутому. Четыре сочетания + «подтяжка упала»:
  сырой ✓ подтянутый ✓ → показан подтянутый;  сырой ✗ подтянутый ✓ → показан подтянутый;  сырой ✓ подтянутый ✗ → комплект восстановлен, показан СЫРОЙ («сорвала замену — откат»);
  сырой ✗ подтянутый ✗ → отказ, первый план;  подтяжка упала на полпути: сырой ✓ → восстановлен и показан сырой, сырой ✗ → отказ, первый план.
Что проверяется в каждом: решение `reshit` относится ровно к тому комплекту, который лежит в задании после шага (печать всех файлов комплекта и sha плана), а не к соседнему.

Точные пути: `tests/floorplan/test_try_vtoroj_strahovka.py` (этот файл, страховка + счёт/статистика), `tests/floorplan/test_try_vtoroj_prohod.py::test_no_daily_ceiling_31st_call_goes_through`,
`::test_old_max_v_sutki_key_is_a_clear_error_with_reason_not_silent`, `::test_repo_rules_file_is_on_and_has_files` (настройки репо, строгая схема T-18 r3)."""
import json
import shutil
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan'))
sys.path.insert(1, str(ROOT / 'tools' / 'ops'))
sys.path.insert(2, str(Path(__file__).resolve().parent))
import try_vtoroj_prohod as V  # noqa: E402
from test_try_vtoroj_prohod import NEW_NAME, OLD_NAME, ON, POD, ON_POD, Fx, mkplan, real_zamena  # noqa: E402

ON_STRAH = dict(ON_POD, podtyazhka_strahovka=True)


def derevo(fx):
    """Весь показываемый комплект задания: файлы `<opus>` (без папки второго прохода), `out/`, ярлык листа, `ruki.json` → {путь: текст}."""
    d = {}
    for imya, p, papka in V._komplekt_puti(fx.ctx, fx.opus):
        if papka and p.is_dir():
            for f in sorted(p.rglob('*')):
                rel = f.relative_to(p)
                if f.is_file() and not (imya == 'opus' and (rel.parts[0] == V.DIR or rel.as_posix() == V.PASPORT_FAJL)):
                    d[f'{imya}/{rel.as_posix()}'] = f.read_bytes()
        elif not papka and p.is_file():
            d[imya] = p.read_bytes()
    return d


def reshit_po_imeni(monkeypatch, ok_syroj, ok_podtyanutyj, seen=None):
    """Настоящее `reshit` — чужой модуль; тут оно решает по плану, который ему отдали: сырой новый (`NEW_NAME`) — одно решение, подтянутый (`POD`) — другое. Так видно, по какому комплекту решили."""
    def reshit(old, new, pravila, listing_text):
        nm = new['plan']['name']
        if seen is not None:
            seen.append(nm)
        ok = {NEW_NAME: ok_syroj, POD: ok_podtyanutyj}[nm]
        return ok, f'правило: {nm} {"да" if ok else "нет"}', [{'kod': 'v3', 'ok': ok, 'tekst': f'{nm}'}]
    monkeypatch.setitem(sys.modules, 'zamena', SimpleNamespace(reshit=reshit))


def podtyazhka(fx, moment, boom=False):
    """Подтяжка НАСТОЯЩЕГО вида: переписывает план, замер, `out/`, ярлык листа, `ruki.json`, добавляет новые файлы (журнал, рабочая папка) и убирает один свой — потом может упасть на полпути."""
    def fn(ctx, col2, res2, itog):
        moment['do'] = derevo(fx)                                                      # комплект в тот миг, когда подтяжка берёт его в работу = сырой комплект
        (fx.opus / 'plan-clean.json').write_text(json.dumps(mkplan(POD, rooms=3), ensure_ascii=False), encoding='utf-8')
        (fx.opus / 'overlay' / 'walls.csv').write_text('стена,длина_px,доля_на_чернилах,класс\nw1,100,0.5,сдвинута\n', encoding='utf-8')
        (fx.opus / 'podtyazhka.json').write_text('{"posle": true}', encoding='utf-8')
        (fx.opus / 'podtyazhka-posle' / 'k0').mkdir(parents=True)
        (fx.opus / 'podtyazhka-posle' / 'k0' / 'overlay.json').write_text('{"k": 0}', encoding='utf-8')
        (fx.opus / 'overlay' / 'novyj-zamer.json').write_text('{"zamer": "posle"}', encoding='utf-8')
        (fx.opus / 'polnyj' / 'itog.json').unlink()                                      # подтяжка убрала файл сырого комплекта — восстановление обязано вернуть
        (fx.root / 'out' / 'result.json').write_text('{"v": "podtyanutyj"}', encoding='utf-8')
        (fx.root / 'out' / 'novyj.png').write_bytes(b'png')
        (fx.run / 'table.tsv').write_text('# шапка\nлист\tвердикт\n%s\tподтянутый\n' % fx.sid, encoding='utf-8')
        (fx.wd / 'ruki.json').write_text('{"ok": 3}', encoding='utf-8')
        if boom:
            raise RuntimeError('подтяжка упала на полпути')
        return col2, {'marker': 'podtyanutyj', 'etazhi': {'celostnost': []}}
    return fn


@pytest.fixture
def fx(tmp_path):
    return Fx(tmp_path, runs=True)


@pytest.mark.parametrize('ok_s,ok_p,pokazano', [(True, True, 'podtyanutyj'), (False, True, 'podtyanutyj'), (True, False, 'syroj'), (False, False, 'pervyj')])
def test_strahovka_four_combinations_decision_is_the_shown_set(fx, monkeypatch, ok_s, ok_p, pokazano):
    seen, moment = [], {}
    reshit_po_imeni(monkeypatch, ok_s, ok_p, seen)
    do = fx.state()                                                                       # первый вариант (нынешний план покупателя) целиком
    res = fx.go(r=ON_STRAH, podtyazhka_fn=podtyazhka(fx, moment))
    blk, itog = res['etazhi']['vtorojProhod'], fx.itog()
    assert seen == [NEW_NAME, POD]                                                        # решили по обоим: сначала по сырому (до подтяжки), потом по подтянутому
    assert [m['who'] for m in fx.mera_calls] == ['old', 'new', 'new'] and itog['strahovka']['syroj']['ok'] is ok_s and itog['strahovka']['podtyanutyj']['ok'] is ok_p
    assert itog['strahovka']['pokazano'] == pokazano
    if pokazano == 'podtyanutyj':
        assert res['marker'] == 'podtyanutyj' and blk['itog'] == 'zamenen' and fx.opus_plan_name() == POD
        assert fx.itog()['podtyazhka'] == 'новый план — после подтяжки с защитой' and blk['proverki'][0] == {'kod': 'podtyazhka_novogo', 'ok': True, 'tekst': 'новый план — после подтяжки с защитой'}
        assert (fx.root / 'out' / 'result.json').read_text(encoding='utf-8') == '{"v": "podtyanutyj"}'               # показан результат подтяжки целиком
    elif pokazano == 'syroj':
        assert res['marker'] == 'new' and res.get('etazhi', {}).get('celostnost') == [] and blk['itog'] == 'zamenen' and fx.opus_plan_name() == NEW_NAME
        assert derevo(fx) == moment['do']                                                 # весь сырой комплект на месте: каждый файл как был в миг начала подтяжки (план, замер, out/, ярлык листа, ruki.json, убранный подтяжкой файл)
        assert itog['podtyazhka'] == 'сорвала замену — откат' and blk['proverki'][0] == {'kod': 'podtyazhka_novogo', 'ok': False, 'tekst': 'подтяжка нового плана сорвала замену — откат'}
        assert 'показан сырой новый' in blk['pochemu'] and blk['pochemu'].startswith('правило: НОВЫЙ да')
        assert itog['strahovka']['plan_sha'] == V._sha_plana(json.loads((fx.opus / 'plan-clean.json').read_text(encoding='utf-8')))     # решали по плану, который показан
        assert not (fx.opus / 'podtyazhka-posle').exists() and not (fx.opus / 'overlay' / 'novyj-zamer.json').exists()
        sled = fx.opus / 'vtoroj-prohod' / V.POD_SLED / 'opus'                           # лишнее убрано переименованием, не удалено
        assert (sled / 'podtyazhka-posle' / 'k0' / 'overlay.json').is_file() and (sled / 'overlay' / 'novyj-zamer.json').is_file() and not (fx.root / 'out' / 'novyj.png').exists()
        assert (fx.opus / 'vtoroj-prohod' / V.POD_SLED / 'out' / 'novyj.png').is_file()
    else:
        assert res['marker'] == 'old' and blk['itog'] == 'ostavlen' and fx.state() == do and fx.opus_plan_name() == OLD_NAME            # как без страховки: первый план, всё вернулось
        assert blk['pochemu'] == 'не заменён: правило: ПОСЛЕ-ПОДТЯЖКИ нет'                 # причина — по подтянутому, как без страховки
    assert V.schetchik(fx.runs_base)['zamenen' if pokazano != 'pervyj' else 'ostavlen'] == 1


@pytest.mark.parametrize('ok_s', [True, False])
def test_strahovka_podtyazhka_crash_midway(fx, monkeypatch, ok_s):
    seen, moment = [], {}
    reshit_po_imeni(monkeypatch, ok_s, True, seen)
    do = fx.state()
    res = fx.go(r=ON_STRAH, podtyazhka_fn=podtyazhka(fx, moment, boom=True))
    blk, itog = res['etazhi']['vtorojProhod'], fx.itog()
    assert seen == [NEW_NAME]                                                             # подтянутого нет — решение только по сырому
    assert itog['strahovka']['podtyanutyj']['ok'] is None and 'подтяжка упала' in itog['strahovka']['podtyanutyj']['pochemu']
    if ok_s:                                                                              # сырой прошёл — подтяжка, упавшая на полпути, его не срывает: комплект восстановлен и показан
        assert res['marker'] == 'new' and blk['itog'] == 'zamenen' and fx.opus_plan_name() == NEW_NAME and derevo(fx) == moment['do']
        assert itog['podtyazhka'] == 'упала — откат к сырому' and itog['strahovka']['pokazano'] == 'syroj'
        assert not (fx.opus / 'podtyazhka-posle').exists() and (fx.opus / 'polnyj' / 'itog.json').is_file()
    else:                                                                                 # сырой не прошёл — как без страховки: отказ и первый план, счёт «правило упало»
        assert res['marker'] == 'old' and blk['itog'] == 'ostavlen' and fx.state() == do and 'подтяжка нового плана упала' in blk['pochemu']
        assert itog['podtyazhka'] == 'подтяжка упала' and [p['kod'] for p in blk['proverki']] == [V.SBOJ_UPALO] and V.schetchik(fx.runs_base)[V.SBOJ_UPALO] == 1


def test_strahovka_restore_not_matching_snapshot_means_refusal_and_first_plan(fx, monkeypatch):
    """Решение = показанный комплект: если после отката печать комплекта не совпала со снимком сырого (восстановление не вышло), показывать сырой нельзя — отказ и первый план."""
    reshit_po_imeni(monkeypatch, True, False)
    monkeypatch.setattr(V, '_komplekt_vernut', lambda *a, **k: [])                         # откат «ничего не сделал» — подтянутые файлы остались
    do = fx.state()
    res = fx.go(r=ON_STRAH, podtyazhka_fn=podtyazhka(fx, {}))
    blk, itog = res['etazhi']['vtorojProhod'], fx.itog()
    assert res['marker'] == 'old' and blk['itog'] == 'ostavlen' and 'не совпало со снимком' in blk['pochemu'] and itog['strahovka']['pokazano'] == 'pervyj'
    assert itog['podtyazhka'] == 'откат к сырому не вышел' and blk['proverki'][0]['kod'] == V.STRAH_KOD
    assert fx.opus_plan_name() == OLD_NAME and (fx.root / 'out' / 'result.json').read_text(encoding='utf-8') == do['out']


def test_strahovka_off_is_as_before_no_extra_measure_no_snapshot(fx, monkeypatch):
    """Ключ выкл (умолчание) — как до страховки: подтяжка → одна мерка нового → решение; снимка нет, поля `strahovka` нет; сырой не считается, даже если он прошёл бы."""
    seen = []
    reshit_po_imeni(monkeypatch, True, False, seen)
    do = fx.state()
    res = fx.go(r=ON_POD, podtyazhka_fn=podtyazhka(fx, {}))                               # podtyazhka_strahovka не задан → False
    itog = fx.itog()
    assert seen == [POD] and [m['who'] for m in fx.mera_calls] == ['old', 'new'] and res['marker'] == 'old' and fx.state() == do
    assert 'strahovka' not in itog and not (fx.opus / 'vtoroj-prohod' / V.SYROJ_DIR).exists() and itog['podtyazhka'] == 'новый план — после подтяжки с защитой'


def test_strahovka_needs_podtyazhka_switch_and_function(tmp_path, monkeypatch):
    """Страховка без подтяжки нечего страховать: подтяжка выкл или шага нет — прежний путь с пометкой «нет подтяжки нового плана», снимка нет."""
    reshit_po_imeni(monkeypatch, True, True)
    for r, kw in ((dict(ON, podtyazhka_strahovka=True), 'fn'), (ON_STRAH, None)):
        f = Fx(tmp_path / ('x' + str(kw)), runs=True)
        res = f.go(r=r, **({'podtyazhka_fn': podtyazhka(f, {})} if kw else {}))
        assert res['etazhi']['vtorojProhod']['proverki'][0] == {'kod': 'podtyazhka_novogo', 'ok': False, 'tekst': 'нет подтяжки нового плана'}
        assert 'strahovka' not in f.itog() and not (f.opus / 'vtoroj-prohod' / V.SYROJ_DIR).exists()


def test_komplekt_snyat_and_vernut_roundtrip_nothing_deleted(fx):
    """Снимок и возврат комплекта: изменённое — из снимка, пропавшее — из снимка, лишнее — в сторону (не удалено), печать после возврата = печати снимка."""
    kom, sled = fx.opus / 'vtoroj-prohod' / V.SYROJ_DIR, fx.opus / 'vtoroj-prohod' / V.POD_SLED
    (fx.opus / 'vtoroj-prohod').mkdir(exist_ok=True)
    do = derevo(fx)
    pech = V._komplekt_snyat(fx.ctx, fx.opus, kom)
    assert json.loads((kom / 'pechat.json').read_text(encoding='utf-8')) == pech and set(pech) == {'opus', 'out', 'table.tsv', 'ruki.json'}
    assert 'vtoroj-prohod' not in ' '.join(pech['opus'])                                  # папка второго прохода в комплект не входит (иначе снимок снимал бы сам себя)
    (fx.opus / 'plan.json').write_text('{"portit": 1}', encoding='utf-8')
    (fx.opus / 'overlay' / 'fit.json').unlink()
    (fx.opus / 'tuda' / 'gluboko').mkdir(parents=True)
    (fx.opus / 'tuda' / 'gluboko' / 'lishnij.txt').write_text('x', encoding='utf-8')
    (fx.root / 'out' / 'lishnij.png').write_bytes(b'x')
    (fx.run / 'table.tsv').unlink()
    (fx.wd / 'ruki.json').write_text('{}', encoding='utf-8')
    ushli = V._komplekt_vernut(fx.ctx, fx.opus, kom, pech, sled)
    assert derevo(fx) == do and V._pechat_komplekta(fx.ctx, fx.opus) == pech
    assert sorted(ushli) == ['opus/tuda', 'out'] and not (fx.opus / 'tuda').exists()                # новая папка `<opus>` унесена целиком; `out/` подтянутого — целиком
    assert (sled / 'opus' / 'tuda' / 'gluboko' / 'lishnij.txt').read_text(encoding='utf-8') == 'x' and (sled / 'out' / 'lishnij.png').read_bytes() == b'x'
    assert (sled / 'ruki.json').read_text(encoding='utf-8') == '{}'                         # подтянутый ярлык листа/`ruki.json` сохранён копией, на месте — снимок
    assert (fx.opus / 'vtoroj-prohod' / V.OTKAT_GOTOV).is_file() and not (fx.opus / 'vtoroj-prohod' / V.OTKAT_IDET).exists()      # откат внешних частей закончен
    assert not (sled / V.VERNUT_TMP / 'out').exists() and not (sled / V.VERNUT_TMP / 'ruki.json').exists()    # заготовки из снимка встали на место


# ── откат страховки при обрыве (совет 271 п.7) и НАСТОЯЩАЯ пара kazan-7723203 (совет 271 п.8) ─────────────────────────

class Obryv(BaseException):
    """Процесс убили или выключили посреди отката: не `Exception` — ничего не ловит и не доделывает (как «обрыв после каждого действия» в T-21Б)."""


def gonka_otkata(tmp, obryv_na=None):
    """Один шаг «сырой ✓ / подтянутый ✗» (откат идёт). Считает файловые действия (`shutil.copy2`, `os.replace`) ТОЛЬКО внутри отката и обрывает n-е из них. → (число действий в откате, стенд, {'do': сырой комплект, 'posle': подтянутый})."""
    import try_polnyj as TP
    with pytest.MonkeyPatch.context() as mp:
        reshit_po_imeni(mp, True, False)
        f, moment, sch = Fx(tmp, runs=True), {}, {'n': 0, 'v_otkate': False}
        podtyazhka_f = podtyazhka(f, moment)

        def pod(ctx, col2, res2, itog):
            out = podtyazhka_f(ctx, col2, res2, itog)
            moment['posle'] = derevo(f)                                                     # подтянутый комплект целиком — каким он был в миг, когда откат начался
            return out

        def obertka(real):
            def fn(*a, **k):
                if sch['v_otkate']:
                    sch['n'] += 1
                    if obryv_na == sch['n']:
                        raise Obryv(f'обрыв на действии {sch["n"]} отката')
                return real(*a, **k)
            return fn
        mp.setattr(V.shutil, 'copy2', obertka(V.shutil.copy2))
        mp.setattr(V.os, 'replace', obertka(V.os.replace))
        mp.setattr(TP, '_kontrol_hook', obertka(lambda shag: None))                           # шаги самого установщика (nachalo / kopiya / posle-obmena …) — тоже точки обрыва
        vernut = V._komplekt_vernut

        def vernut_s_oknom(*a, **k):
            sch['v_otkate'] = True
            try:
                return vernut(*a, **k)
            finally:
                sch['v_otkate'] = False
        mp.setattr(V, '_komplekt_vernut', vernut_s_oknom)
        try:
            f.go(r=ON_STRAH, podtyazhka_fn=pod)
        except Obryv:
            pass
        return sch['n'], f, moment


def test_strahovka_obryv_posredine_otkata_ne_ostavlyaet_smes(tmp_path):
    """Обрыв отката на КАЖДОМ действии (файловом и шаге установщика; совет 271 п.7). После обрыва (и обычного подъёма установщика: оборванный запасной обмен `<opus>` возвращает прежний) показываемый комплект —
    `<opus>`, `out/`, ярлык листа, `ruki.json` — ЦЕЛИКОМ сырой или ЦЕЛИКОМ подтянутый. Единственное окно — между обменом `<opus>` и подстановкой внешних частей: там `<opus>` уже целиком сырой, а в
    `<opus>/vtoroj-prohod` лежит метка `otkat-idet.json` (смесь видна, откат дописывается из заготовок); до обмена и после конца метки нет, комплект целый."""
    import try_polnyj as TP
    n, _f, _m = gonka_otkata(tmp_path / 'sch')
    assert n >= 8                                                                          # в откате есть из чего ломаться: шаги установщика, правка копии, подстановка out/ярлыка/ruki
    smesi, okno = [], 0
    for k in range(1, n + 1):
        _n, f, m = gonka_otkata(tmp_path / f'k{k}', obryv_na=k)
        TP.ustanovit_v_kopii(f.opus, lambda stage, put: None)                              # обычный подъём после обрыва: сперва подбор остатков (оборванный запасной обмен), потом пустая установка
        teper, metka = derevo(f), (f.opus / 'vtoroj-prohod' / V.OTKAT_IDET).exists()
        if metka:
            okno += 1
            if {a: b for a, b in teper.items() if a.startswith('opus/')} != {a: b for a, b in m['do'].items() if a.startswith('opus/')}:
                smesi.append(k)                                                            # метка есть, а `<opus>` не целиком сырой
        elif teper != m['do'] and teper != m['posle']:
            smesi.append(k)
    assert not smesi, f'обрыв на действиях {smesi} из {n} оставляет смесь сырого и подтянутого комплекта без метки'
    assert 0 < okno < n                                                                    # окно с меткой есть, но оно не весь откат: до обмена и после конца комплект целый


def test_strahovka_otkat_s_nastoyashchim_pasportom_pokazyvaet_syroj(tmp_path, monkeypatch):
    """Стык с паспортом T-19 ч.4 (Astra otvet-11): общий установщик ДОПИСЫВАЕТ в `pasport.json` строку `ustanovki` (откат — тоже установка). Печать комплекта по паспорту раньше давала ложное несовпадение:
    правильный откат считался порчей и покупатель получал первый план вместо хорошего сырого нового. С настоящим паспортом (`etazhi/pasport_zadaniya.py`): показан СЫРОЙ, файлы комплекта — как были,
    история `ustanovki` не потеряна (прежние строки на месте, добавлена строка самого отката)."""
    import try_polnyj as TP
    f = Fx(tmp_path, runs=True)
    pz, bylo = TP._pasport(), {}
    if not hasattr(pz, 'dopisat_ustanovku'):
        pytest.skip('нужен T-19 ч.4 (pasport_zadaniya.dopisat_ustanovku, origin/T-20261206-19-4): тест считается в сборке с ней — до неё установщик в паспорт ничего не дописывает')
    peresobrat_f = f.peresobrat()

    def peresobrat():                                                                   # паспорт кладём туда же, где он будет лежать к снимку сырого комплекта (второй install без `start` паспорт убирает — отдельная находка в отчёте)
        out = peresobrat_f()
        pz.zapisat(f.opus, repo=ROOT, start=pz.snyat_start(ROOT), ustanovka_put='obmen')
        assert pz.dopisat_ustanovku(f.opus, 'install.install', 'obmen') and pz.dopisat_ustanovku(f.opus, 'try_etazhi._ustanovit_zamer', 'obmen')
        bylo.update(json.loads((f.opus / V.PASPORT_FAJL).read_text(encoding='utf-8')))
        return out
    reshit_po_imeni(monkeypatch, True, False)
    moment = {}
    res = f.go(r=ON_STRAH, podtyazhka_fn=podtyazhka(f, moment), peresobrat=peresobrat)
    sv = f.itog()['strahovka']
    assert sv['pokazano'] == 'syroj' and 'plan_sha' in sv, sv                         # не «после отката комплект не совпал со снимком»
    assert res['marker'] == 'new' and derevo(f) == moment['do']
    teper = json.loads((f.opus / V.PASPORT_FAJL).read_text(encoding='utf-8'))
    assert teper['ustanovki'][:len(bylo['ustanovki'])] == bylo['ustanovki'] and len(teper['ustanovki']) == len(bylo['ustanovki']) + 1     # история цела + строка самого отката
    assert teper['ustanovki'][-1]['kto'] == 'try_vtoroj_prohod._komplekt_vernut' and teper['zachet'] == pz.zachet(teper)


KAZAN = ROOT / 'tests' / 'floorplan' / 'fixtures' / 'strahovka_kazan_7723203.json'


@pytest.mark.parametrize('podtyanutyj,pokazano', [('celyj', 'podtyanutyj'), ('bez_verhnej_steny', 'syroj')])
def test_strahovka_real_kazan_7723203_real_reshit(tmp_path, monkeypatch, podtyanutyj, pokazano):
    """НАСТОЯЩИЕ планы листа kazan-7723203 и НАСТОЯЩЕЕ правило `etazhi/zamena.py` (не подмена): нынешний нехороший, сырой новый проходит всё (совет 267: «на сыром проходит всё»), подтянутый — настоящий вариант живого прогона.
    На сегодняшнем коде настоящая подтяжка замену НЕ срывает (сайт 06.12 отказал на старом коде подтяжки b1a8fdee0: «ploshchadi, kontur») → показан подтянутый. Срыв подтяжкой — тот же план без верхней стены `wT1`
    (контур разомкнут, класс отказа сайта): настоящее правило отвечает «не прошло — kontur» → комплект возвращён, показан сырой. Мерка В3 — записанная у настоящих планов (картинок листа в тесте нет); у подтянутого — настоящая доля на линии 0.793."""
    real_zamena(monkeypatch)
    D = json.loads(KAZAN.read_text(encoding='utf-8'))
    fx = Fx(tmp_path, runs=True)
    old = dict(D['old'], plan=dict(D['old']['plan'], name=OLD_NAME))
    raw_plan, pul_plan = dict(D['syroj']['plan'], name=NEW_NAME), dict(D['podtyanutyj']['plan'], name=POD)
    if podtyanutyj == 'bez_verhnej_steny':
        pul_plan['levels'][0]['walls'] = [w for w in pul_plan['levels'][0]['walls'] if w['id'] != 'wT1']
    snap = tmp_path / 'opus.pervyj'
    shutil.copytree(fx.opus, snap)                                                         # первый вариант (как `step` берёт его до второго прохода)
    (fx.opus / 'plan-clean.json').write_text(json.dumps(raw_plan, ensure_ascii=False), encoding='utf-8')     # во втором проходе нарисован СЫРОЙ новый
    (fx.opus / 'overlay' / 'fit.json').write_text(json.dumps(D['syroj']['fit']), encoding='utf-8')
    (fx.opus / 'overlay.json').write_text(json.dumps(OV_GOOD_K), encoding='utf-8')
    col2 = {'plan': fx.opus / 'plan-clean.json', 'overlay': OV_GOOD_K, 'fit': fx.opus / 'overlay' / 'fit.json', 'guard': {}, 'verdict': 'проверено'}
    res2 = {'marker': 'new', 'etazhi': {'celostnost': D['syroj']['celostnost']}}

    def mera(plan_path, sheet, fit_path, ov, walls_csv, kind):
        nm = json.loads(Path(plan_path).read_text(encoding='utf-8'))['name']
        if nm == OLD_NAME:
            return {'ocenka': D['old']['ocenka'], 'klassy': D['old']['klassy']}
        oc = dict(D['syroj']['ocenka'])
        if nm == POD:
            oc['na_linii'] = D['podtyanutyj']['na_linii']                                    # настоящая замеренная доля подтянутого
        return {'ocenka': oc, 'klassy': D['syroj']['klassy']}
    moment = {}

    def pod(ctx, c2, r2, itog_):
        moment['do'] = derevo(fx)
        (fx.opus / 'plan-clean.json').write_text(json.dumps(pul_plan, ensure_ascii=False), encoding='utf-8')
        (fx.opus / 'podtyazhka.json').write_text('{"posle": true}', encoding='utf-8')
        (fx.opus / 'podtyazhka-posle' / 'k1').mkdir(parents=True)
        (fx.opus / 'podtyazhka-posle' / 'k1' / 'overlay.json').write_text(json.dumps({'на_линии': D['podtyanutyj']['na_linii']}), encoding='utf-8')
        (fx.root / 'out' / 'result.json').write_text('{"v": "podtyanutyj"}', encoding='utf-8')
        return c2, {'marker': 'podtyanutyj', 'etazhi': {'celostnost': D['syroj']['celostnost']}}
    wd = fx.opus / V.DIR
    wd.mkdir(exist_ok=True)
    itog = {}
    V._so_strahovkoj(fx.ctx, col2, res2, mera, pod, ON_STRAH, itog, fx.opus, snap, wd, fx.sheet, old, '')
    sv = itog['strahovka']
    assert sv['syroj']['ok'] is True and sv['syroj']['pochemu'].startswith('заменён: нынешний нехороший, новый хороший, все проверки прошли')       # на сыром проходит всё (настоящее правило)
    assert sv['pokazano'] == pokazano
    if pokazano == 'podtyanutyj':
        assert sv['podtyanutyj']['ok'] is True and itog['itog'] == 'zamenen' and itog['podtyazhka'] == 'новый план — после подтяжки с защитой'
        assert V._sha_plana(json.loads((fx.opus / 'plan-clean.json').read_text(encoding='utf-8'))) == V._sha_plana(pul_plan)
    else:
        assert sv['podtyanutyj']['ok'] is False and 'kontur' in sv['podtyanutyj']['pochemu'] and sv['podtyanutyj']['pochemu'].startswith('не заменён: не прошло')
        assert itog['itog'] == 'zamenen' and itog['podtyazhka'] == 'сорвала замену — откат' and sv['plan_sha'] == V._sha_plana(raw_plan)
        assert derevo(fx) == moment['do'] and V._sha_plana(json.loads((fx.opus / 'plan-clean.json').read_text(encoding='utf-8'))) == sv['plan_sha']      # комплект целиком сырой
        assert [p['kod'] for p in itog['proverki'][1:]][:3] == ['ne_3d', 'staryj_nehoroshij', 'novyj_horoshij'] and all(p['ok'] for p in itog['proverki'][1:])     # проверки настоящего правила по сырому


OV_GOOD_K = {'overlay_status': 'легло', 'на_линии': 0.839}


# ── счёт вторых проходов — только статистика (владелец TG 3713) ────────────────────────────────────────────────────

def test_statistics_by_source_progon_and_windows(tmp_path, monkeypatch, capsys):
    base = tmp_path / 'runs'
    for ist, prog in (('pokupatel', None),) * 3 + (('zachet', 'Z-7'),) * 5 + (('proba', None),) * 2:
        V.zapisat_vyzov(base, 'J', ist, prog)
    V.zapisat_vyzov(base, 'старая-запись')                                                # без метки (до учёта источника) — НЕ «покупатель»
    V.zapisat_vyzov(base, 'странная', 'chto-to', None)
    with open(base / V.RUNS_FILE, 'a', encoding='utf-8') as f:
        f.write(json.dumps({'t': 1.0, 'job': 'давно', 'istochnik': 'zachet'}) + '\nмусор\n')    # старше суток и битая строка не считаются
    V.zapisat_vorota(base, 'J', 'ворота лимита: stop', 'zachet', 'Z-7')
    st = V.statistika(base)
    assert st['vsego'] == 12 and st['po_istochniku'] == {'pokupatel': 3, 'zachet': 5, 'proba': 2, V.NEIZVESTNO: 1, V.BEZ_METKI: 1}
    assert st['progony'] == {'Z-7': 5} and st['vorota']['vsego'] == 1 and st['vorota']['po_istochniku']['zachet'] == 1
    assert V.sutki(base) == 12 and V.statistika(base, dney=1e6)['vsego'] == 13 and V.sutki(base, dney=1e6) == 13
    s = V.stroki_statistiki(st)
    assert s[0] == 'вторых проходов за сутки: 12 (покупатели 3, зачёт 5, пробы 2, без метки источника (старые записи) 1, неизвестный источник 1)'
    assert s[1] == 'по прогонам (progon_id): Z-7 — 5' and s[2].startswith('ворота лимита подписки (защита учётки, не наш потолок) остановили вызов: 1 (покупатели 0, зачёт 1, пробы 0)')
    assert V.main(['statistika', '--base', str(base), '--sutki', '1']) == 0
    out = capsys.readouterr().out.splitlines()
    assert out == s
    assert V.main(['statistika', '--base', str(tmp_path / 'пусто')]) == 0 and capsys.readouterr().out.splitlines()[0] == 'вторых проходов за сутки: 0 (покупатели 0, зачёт 0, пробы 0)'


def test_source_and_progon_come_from_run_not_from_a_guess(tmp_path, monkeypatch):
    """Источник — от запуска: `ctx.istochnik` / `TRY_ISTOCHNIK`, номер зачётного прогона — `ctx.progon_id` / `TRY_PROGON_ID`; нет ничего — покупатель (боевой путь); чужое значение — `neizvestno`."""
    monkeypatch.delenv('TRY_ISTOCHNIK', raising=False)
    monkeypatch.delenv('TRY_PROGON_ID', raising=False)
    assert V.istochnik(SimpleNamespace()) == 'pokupatel' and V.progon_id(SimpleNamespace()) is None
    monkeypatch.setenv('TRY_ISTOCHNIK', 'zachet')
    monkeypatch.setenv('TRY_PROGON_ID', 'T-01-ночь')
    assert V.istochnik(SimpleNamespace()) == 'zachet' and V.progon_id(SimpleNamespace()) == 'T-01-ночь'
    assert V.istochnik(SimpleNamespace(istochnik='proba')) == 'proba' and V.istochnik(SimpleNamespace(istochnik='левое')) == V.NEIZVESTNO
    zamena = SimpleNamespace(reshit=lambda o, n, p, t: (True, 'да', [{'kod': 'v3', 'ok': True, 'tekst': 'да'}]))
    monkeypatch.setitem(sys.modules, 'zamena', zamena)
    f = Fx(tmp_path, runs=True)
    f.go()
    zap = json.loads((f.runs_base / V.RUNS_FILE).read_text(encoding='utf-8'))
    assert zap['istochnik'] == 'zachet' and zap['progon_id'] == 'T-01-ночь' and zap['job'] == 'JOB1'
    assert V.statistika(f.runs_base)['po_istochniku']['zachet'] == 1


def test_gate_stop_is_a_separate_statistics_line_and_not_a_ceiling(tmp_path, monkeypatch):
    """Ворота лимита ПОДПИСКИ (`opus_agent.gate`) остановили вызов — это не потолок: запись в отдельный журнал и отдельная строка статистики; первый план остаётся."""
    monkeypatch.delenv('TRY_ISTOCHNIK', raising=False)
    f = Fx(tmp_path, runs=True)
    res = f.go(zapusk=f.zapusk('silent'))                                                 # заглушка отвечает «ворота лимита: stop»
    assert res['marker'] == 'old' and 'Claude не ответил: ворота лимита: stop' in res['etazhi']['vtorojProhod']['pochemu']
    st = V.statistika(f.runs_base)
    assert st['vsego'] == 1 and st['vorota']['vsego'] == 1 and st['vorota']['po_istochniku']['pokupatel'] == 1
    assert V.stroki_statistiki(st)[-1] == 'ворота лимита подписки (защита учётки, не наш потолок) остановили вызов: 1 (покупатели 1, зачёт 0, пробы 0)'
    f2 = Fx(tmp_path / 'b', runs=True)                                                    # прочие неответы воротами не считаются
    monkeypatch.setitem(sys.modules, 'zamena', SimpleNamespace(reshit=lambda *a: (False, 'нет', [])))
    f2.go(zapusk=f2.zapusk('junk'))
    assert V.statistika(f2.runs_base)['vorota']['vsego'] == 0
