"""T-20261205-27: второй проход на /try «Claude рисует план заново» для нехороших (владелец TG 5491/5492/5495, совет 256 § 3) — без сети и без вызовов Claude: агент, счёт сторожа и правило замены подменены.

Что проверяется: выкл (умолчание, файл правил в репо) — шаг ничего не делает и не пишет, задание как было; хороший план и лист-3D не трогаются; нехороший — Claude получает лист и увеличение, СТАРОГО плана
в сообщении нет; область: «не легло» — весь лист, иначе рамка плана +40 %; привязка из преобразования вырезки (туда-обратно сходится); новый план лучше (правило r4 говорит «да») — замена, следы
первой сборки убраны в сторону (иначе резерв старого плана сломал бы повторную сборку); хуже / нет модуля правила / правило упало / Claude молчит / ответ не разобрался / схема не та / счёт упал /
повторная сборка упала — остаётся первый план, ВСЁ вернулось (opus, out/, ярлык листа, ruki.json), задание не падает; потолка вызовов в сутки нет (TG 3713), счёт — статистика по источнику;
страховка подтяжки (T-20261206-22 Б): четыре сочетания «сырой / подтянутый» + подтяжка упала — показан тот комплект, по которому решили; стадии verify/redraw согласованы в воркере, контракте и миграции.
Правило замены и мерка В3 — чужой модуль (`etazhi/zamena.py`, r4, T-20261205-28): здесь подставлен через `sys.modules['zamena']`."""
import json
import os
import re
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan'))
sys.path.insert(1, str(ROOT / 'tools' / 'ops'))
sys.path.insert(2, str(Path(__file__).resolve().parent))
import try_vtoroj_prohod as V  # noqa: E402

ON = dict(V.DEFAULTS, enabled=True)
OV_BAD = {'overlay_status': 'не легло', 'на_линии': 0.30}
OV_PART = {'overlay_status': 'частично', 'на_линии': 0.60}
OV_GOOD = {'overlay_status': 'легло', 'на_линии': 0.90}
OLD_NAME, NEW_NAME = 'СТАРЫЙ-ПЛАН-МАРКЕР', 'НОВЫЙ'
FIT = {'found': 'fit', 'scale_px_per_unit_cm': 0.5, 'shift_px': [30, 20], 'flipy': False, 'rot_deg': 0.0}


def mkplan(name=OLD_NAME, rooms=2):
    w = [{'id': 'w1', 'from': [0, 0], 'to': [4, 0], 'kind': 'exterior'}, {'id': 'w2', 'from': [4, 0], 'to': [4, 3], 'kind': 'exterior'},
         {'id': 'w3', 'from': [4, 3], 'to': [0, 3], 'kind': 'exterior'}, {'id': 'w4', 'from': [0, 3], 'to': [0, 0], 'kind': 'exterior'},
         {'id': 'w5', 'from': [2, 0], 'to': [2, 3], 'kind': 'interior'}]
    rm = [{'id': 'r1', 'name': 'Гостиная', 'polygon': [[0, 0], [2, 0], [2, 3], [0, 3]], 'area': 6.0},
          {'id': 'r2', 'name': 'Спальня', 'polygon': [[2, 0], [4, 0], [4, 3], [2, 3]], 'area': 6.0}]
    if rooms == 3:
        w.append({'id': 'w6', 'from': [2, 1.5], 'to': [4, 1.5], 'kind': 'interior'})
        rm = [rm[0], {'id': 'r2', 'name': 'Спальня', 'polygon': [[2, 0], [4, 0], [4, 1.5], [2, 1.5]], 'area': 3.0},
              {'id': 'r3', 'name': 'Детская', 'polygon': [[2, 1.5], [4, 1.5], [4, 3], [2, 3]], 'area': 3.0}]
    return {'version': 1, 'name': name, 'units': 'm', 'levels': [{
        'id': 'L0', 'walls': w, 'rooms': rm,
        'openings': [{'id': 'd_entrance1', 'wall': 'w1', 'type': 'door', 'offset': 0.5, 'width': 0.9}, {'id': 'd1', 'wall': 'w5', 'type': 'door', 'offset': 1.0, 'width': 0.9},
                     {'id': 'win1', 'wall': 'w3', 'type': 'window', 'offset': 1.0, 'width': 1.2}, {'id': 'win2', 'wall': 'w2', 'type': 'window', 'offset': 1.0, 'width': 1.2}]}]}


def raw_otvet(plan, per, fit=FIT):
    """Ответ Claude: тот же план в пикселях картинки 2 (лист → картинка 2 по `perehod.json`): так, как его возвращает модель по приписке."""
    s, (sx, sy), (kx, ky), (x0, y0) = fit['scale_px_per_unit_cm'], fit['shift_px'], per['k'], per['oblast'][:2]
    kk = (kx + ky) / 2

    def P(q):
        return [round((q[0] * 100 * s + sx - x0) * kx, 3), round((q[1] * 100 * s + sy - y0) * ky, 3)]

    def L(a):
        return round(a * 100 * s * kk, 3)
    raw = json.loads(json.dumps(plan))
    raw['units'], raw['px_per_m'] = 'px', round(100 * s * kk, 6)
    for lv in raw['levels']:
        for w in lv['walls']:
            w['from'], w['to'] = P(w['from']), P(w['to'])
        for o in lv['openings']:
            o['offset'], o['width'] = L(o['offset']), L(o['width'])
        for r in lv['rooms']:
            r['polygon'] = [P(q) for q in r['polygon']]
    return raw


class Fx:
    """Папка задания как у /try: <wd>/etazhi/{plans/<sid>/plan.png, run/<sid>/opus/…}, out/, run/table.tsv, wd/ruki.json — состояние ПОСЛЕ первой сборки результата."""

    def __init__(self, tmp: Path, ov_old=OV_BAD, ov_new=OV_GOOD, runs: bool = False):
        from PIL import Image
        self.wd = tmp / 'wd'
        self.root = self.wd / 'etazhi'
        self.plans, self.run, self.sid = self.root / 'plans', self.root / 'run', 'try-AAAA'
        self.opus = self.run / self.sid / 'opus'
        (self.opus / 'overlay').mkdir(parents=True)
        (self.plans / self.sid).mkdir(parents=True)
        Image.new('RGB', (400, 300), 'white').save(self.plans / self.sid / 'plan.png')
        self.sheet = self.plans / self.sid / 'plan.png'
        self.old = mkplan()
        self.ov_old, self.ov_new = ov_old, ov_new
        for n, d in (('plan.json', self.old), ('plan-clean.json', self.old), ('guard.json', {'исход': 'готово'}), ('overlay.json', ov_old)):
            (self.opus / n).write_text(json.dumps(d, ensure_ascii=False), encoding='utf-8')
        (self.opus / 'overlay' / 'fit.json').write_text(json.dumps(FIT), encoding='utf-8')
        (self.opus / 'overlay' / 'walls.csv').write_text('стена,длина_px,доля_на_чернилах,класс\nw1,100,0.9,на линии\n', encoding='utf-8')
        self.zamer_svoj()
        (self.opus / 'polnyj').mkdir()
        (self.opus / 'polnyj' / 'itog.json').write_text('{"verdict": "проверено"}', encoding='utf-8')
        self.pre = sorted(p.name for p in self.opus.iterdir())                           # что лежало ДО первой сборки результата
        (self.opus / 'plan-clean.do-pravil.json').write_text(json.dumps(self.old), encoding='utf-8')   # следы первой сборки (резерв старого плана и др.)
        (self.opus / 'podtyazhka.json').write_text('{"old": true}', encoding='utf-8')
        (self.run / 'table.tsv').write_text('# шапка\nлист\tвердикт\n%s\tстарый\n' % self.sid, encoding='utf-8')
        (self.root / 'out').mkdir()
        (self.root / 'out' / 'result.json').write_text('{"v": "old"}', encoding='utf-8')
        (self.wd / 'ruki.json').write_text('{"ok": 1}', encoding='utf-8')
        self.stages, self.runs_base = [], (tmp / 'runs') if runs else None
        self.ctx = SimpleNamespace(wd=self.wd, root=self.root, plans=self.plans, run=self.run, sid=self.sid, opus=self.opus, sheet=self.sheet, job_id='JOB1',
                                   runs_base=self.runs_base, t={}, stage=self.stages.append)
        self.col = {'plan': self.opus / 'plan-clean.json', 'overlay': ov_old, 'fit': self.opus / 'overlay' / 'fit.json', 'guard': {}, 'verdict': 'проверено'}
        self.res = {'marker': 'old', 'etazhi': {'celostnost': []}}
        self.claude_calls, self.stale_seen, self.zamena_args, self.cel_new, self.mera_calls = [], [], [], [], []
        self.new_plan = mkplan(NEW_NAME, rooms=3)
        self.fit_iz_mesta = False                                                         # True: у нового плана в opus/overlay/fit.json — привязка вырезки (как в бою), а не условная

    def zamer_svoj(self):
        """Замер первого плана свой для состояния (T-20261206-18: `sostoyanie.zagruzit` без печати судит по времени изменения): входы (план, привязка, лист) старше `overlay.json` и `walls.csv`.
        Печать `sostoyanie` (как пишет сборка после T-16) в стенд не кладём: многие тесты сверяют `overlay.json` побайтно с прежним замером; путь с печатью — отдельный тест на kazan-14137580."""
        t0 = 1_780_000_000 * 10**9
        for p in (self.opus / 'plan.json', self.opus / 'plan-clean.json', self.opus / 'overlay' / 'fit.json', self.sheet):
            os.utime(p, ns=(t0,) * 2)
        for p in (self.opus / 'overlay.json', self.opus / 'overlay' / 'walls.csv'):
            os.utime(p, ns=(t0 + 60 * 10**9,) * 2)

    def mera(self, horoshij=None, boom=None):
        """Подставная мерка В3 (`zamena.ocenit` r4 в бою): «хороший» по умолчанию — место «легло»; `horoshij={'old': …, 'new': …}` — задать самому (В3 ≠ доля на линии);
        `boom={'old'|'new': исключение}` — мерка упала на нынешнем / новом плане."""
        def fn(plan_path, sheet, fit_path, ov, walls_csv, kind):
            nm = json.loads(Path(plan_path).read_text(encoding='utf-8'))['name']
            who = 'old' if nm == OLD_NAME else 'new'
            self.mera_calls.append({'who': who, 'sheet': Path(sheet), 'fit': fit_path, 'ov': ov, 'walls': Path(walls_csv), 'kind': kind})
            if boom and who in boom:
                raise boom[who]
            good = (horoshij or {}).get(who, (ov or {}).get('overlay_status') == 'легло')
            return {'ocenka': {'horoshij': good, 'mera': 'В3', 'mesto_verno': good, 'status': (ov or {}).get('overlay_status'), 'na_linii': (ov or {}).get('на_линии')},
                    'klassy': {'w1': 'на линии', 'marker': who}}
        return fn

    # ── подмены ──
    def zapusk(self, mode='ok'):
        def fn(msg, r):
            self.claude_calls.append(msg)
            per = json.loads((self.opus / 'vtoroj-prohod' / 'perehod.json').read_text(encoding='utf-8'))
            if mode == 'silent':
                return {'rc': 1, 'sec': 1.0, 'tekst': '', 'oshibka': 'ворота лимита: stop', 'tokeny': None}
            txt = {'ok': '```json\n' + json.dumps(raw_otvet(self.new_plan, per), ensure_ascii=False) + '\n```',
                   'junk': 'Извините, не смог нарисовать.',
                   'noscheme': '```json\n' + json.dumps(self._bez_steny(raw_otvet(self.new_plan, per)), ensure_ascii=False) + '\n```'}[mode]
            return {'rc': 0, 'sec': 2.0, 'tekst': txt, 'oshibka': '', 'tokeny': 1234}
        return fn

    @staticmethod
    def _bez_steny(raw):
        raw['levels'][0]['openings'][0]['wall'] = 'w99'                                    # проём на несуществующей стене — схема не сходится
        return raw

    def polnyj(self, fail_on=None):
        def fn(ctx, plan_path=None, out='polnyj', mesto=None):
            if fail_on == ('mesto' if mesto else 'obychnyj'):
                return 'счёт упал'
            wd = Path(ctx.opus) / out
            (wd / 'overlay').mkdir(parents=True, exist_ok=True)
            plan = json.loads(Path(plan_path).read_text(encoding='utf-8'))
            (wd / 'plan-clean.json').write_text(json.dumps(plan, ensure_ascii=False), encoding='utf-8')
            (wd / 'overlay.json').write_text(json.dumps(self.ov_new if mesto else OV_BAD), encoding='utf-8')
            (wd / 'guard.json').write_text('{"исход": "готово"}', encoding='utf-8')
            (wd / 'ov-storozh.json').write_text('{}', encoding='utf-8')
            (wd / 'itog.json').write_text(json.dumps({'verdict': 'проверено-новый'}, ensure_ascii=False), encoding='utf-8')
            fit = json.loads(Path(mesto[2]).read_text(encoding='utf-8')) if (mesto and self.fit_iz_mesta) else {'shift_px': [3, 4], 'scale_px_per_unit_cm': 0.6}      # настоящая сборка кладёт данную привязку
            (wd / 'overlay' / 'fit.json').write_text(json.dumps(fit), encoding='utf-8')
            return None
        return fn

    def peresobrat(self, boom=False):
        def fn():
            self.stale_seen.append((self.opus / 'plan-clean.do-pravil.json').exists())          # резерв старого плана на дороге повторной сборки — дефект
            if boom:
                raise RuntimeError('сборка упала')
            (self.opus / 'plan-clean.do-pravil.json').write_text('{"new": true}', encoding='utf-8')
            (self.root / 'out' / 'result.json').write_text('{"v": "new"}', encoding='utf-8')
            (self.wd / 'ruki.json').write_text('{"ok": 2}', encoding='utf-8')
            col2 = {'plan': self.opus / 'plan-clean.json', 'overlay': json.loads((self.opus / 'overlay.json').read_text(encoding='utf-8')), 'fit': self.opus / 'overlay' / 'fit.json',
                    'guard': {}, 'verdict': 'проверено'}
            return col2, {'marker': 'new', 'etazhi': {'celostnost': self.cel_new}}
        return fn

    def go(self, r=ON, zapusk=None, polnyj=None, peresobrat=None, **kw):
        kw.setdefault('listing_text', '')
        kw.setdefault('mera_fn', self.mera())
        self.zamer_svoj()                                                                  # тесты переписывают файлы между сборкой стенда и шагом — замер первого плана снова «свой»
        return V.step(self.ctx, self.col, self.res, peresobrat or self.peresobrat(), zapusk_fn=zapusk or self.zapusk(), polnyj_fn=polnyj or self.polnyj(), r=r, pre=self.pre, **kw)

    def itog(self):
        return json.loads((self.opus / 'vtoroj-prohod' / 'itog.json').read_text(encoding='utf-8'))

    def opus_plan_name(self):
        return json.loads((self.opus / 'plan-clean.json').read_text(encoding='utf-8'))['name']

    def state(self):
        """Всё, что задание берёт у первого варианта: файлы opus (кроме папки второго прохода), out, ярлык листа, ruki.json."""
        d = {p.name: p.read_text(encoding='utf-8') for p in sorted(self.opus.iterdir()) if p.is_file()}
        d['overlay/fit.json'] = (self.opus / 'overlay' / 'fit.json').read_text(encoding='utf-8')
        d['out'] = (self.root / 'out' / 'result.json').read_text(encoding='utf-8')
        d['table'] = (self.run / 'table.tsv').read_text(encoding='utf-8')
        d['ruki'] = (self.wd / 'ruki.json').read_text(encoding='utf-8')
        return d


def forma_old_new(side, d):
    """Что `zamena.reshit` r4 требует на входе (совет 260 § 1, 3): оценка В3 с меткой и булевым horoshij, привязка и классы стен, вид листа. → причина отказа или ''."""
    if not isinstance(d, dict) or not isinstance(d.get('plan'), dict):
        return f'{side}: нет плана'
    o = d.get('ocenka')
    if not isinstance(o, dict) or o.get('mera') != 'В3' or not isinstance(o.get('horoshij'), bool):
        return f'{side}: нет оценки В3'
    if not isinstance(d.get('fit'), dict) or not d['fit'].get('scale_px_per_unit_cm'):
        return f'{side}: нет привязки'
    if not isinstance(d.get('klassy'), dict) or d.get('kind') != 'floor_plan' or not isinstance(d.get('celostnost'), list):
        return f'{side}: нет классов стен / вида листа / целостности'
    return ''


def zamena(monkeypatch, ok=True, why='правило r4: да', boom=False, seen=None):
    def reshit(old, new, pravila, listing_text):
        if seen is not None:
            seen.append((old, new, pravila, listing_text))
        if boom:
            raise ValueError('правило упало')
        bad = forma_old_new('old', old) or forma_old_new('new', new)           # как настоящее правило: чужая форма оценки — отказ, не «пустой нехороший»
        if bad:
            return False, 'не заменён: ' + bad, [{'kod': 'forma', 'ok': False, 'tekst': bad}]
        return ok, why, [{'kod': 'v3', 'ok': ok, 'tekst': why}]
    monkeypatch.setitem(sys.modules, 'zamena', SimpleNamespace(reshit=reshit))


@pytest.fixture
def fx(tmp_path):
    return Fx(tmp_path)


# ── правила и выключатель ─────────────────────────────────────────────────────────────────────────────────────────

def test_repo_rules_file_is_on_and_has_files():
    r = V.rules()
    assert V.DEFAULTS['enabled'] is False                                          # в коде умолчание ВЫКЛ: нет файла правил — шаг молчит
    assert r['enabled'] is False and V.vklyucheno(r) is False                       # с 07.12 в репо ВЫКЛ (T-20261207-28 Ф1, владелец TG 4404, совет 283 §3: замена судит по наложению); было ВКЛ с 06.12 (TG 3596)
    for f in [r['osnova']] + r['zadanie']:
        assert (ROOT / f).is_file(), f
    assert r['model'] and r['effort'] and r['pole_dolya'] == 0.4 and r['ves_list_statusy'] == ['не легло']
    assert 'na_linii_min' not in r and 'na_linii_min' not in V.DEFAULTS            # своей мерки «на линии ≥ 0,8» нет: хороший — по В3 (zamena.ocenit); порогов правила замены тут нет — они в etazhi/zamena.json
    assert r['podtyazhka_strahovka'] is False and V.DEFAULTS['podtyazhka_strahovka'] is False       # страховка подтяжки — выкл, включает директор (T-20261206-22 Б)
    assert r['podtyazhka_novogo'] is True and 'podtyazhka_posle' not in r       # точка подтяжки НОВОГО плана (T-30, до мерки и решения) ВКЛ с 06.12 (ADR-0536)


def test_rules_bad_type_and_unknown_key_are_errors_with_key_name(tmp_path):
    """T-20261206-18: неверный тип и неизвестный ключ — НЕ молчаливое умолчание, а ошибка с именем ключа и причиной; задание при ошибке — «второй проход не применён» (см. тест шага)."""
    p = tmp_path / 'r.json'
    p.write_text(json.dumps({'vtoroj_prohod': {'enabled': 'yes', 'pole_dolya': 'много', 'zadanie': [1], 'effort': 'max', 'poroh_r4': 0.7, '_why': 'пояснение', 'komnat_obyavl': 3}}), encoding='utf-8')
    r = V.rules(p)
    o = ' | '.join(r[V.OSHIBKI])
    assert 'ключ «enabled»' in o and 'ключ «pole_dolya»' in o and 'ключ «zadanie»' in o and 'ключ «poroh_r4»: неизвестный ключ' in o
    assert '«effort»' not in o and '«_why»' not in o and '«komnat_obyavl»' not in o and r['komnat_obyavl'] == 3 and r['effort'] == 'max'
    assert r['enabled'] is False and r['pole_dolya'] == 0.4 and not V.vklyucheno(r)                        # значение при ошибке — умолчание, но шаг не включается
    with pytest.raises(V.NastroikiError) as e:
        V.rules(p, strogo=True)
    assert 'enabled' in str(e.value) and 'poroh_r4' in str(e.value)
    p.write_text(json.dumps({'vtoroj_prohod': {'enabled': True, 'komnat_obyavl': 'три', 'model': ''}}), encoding='utf-8')
    assert [x.split(':')[0] for x in V.rules(p)[V.OSHIBKI]] == ['ключ «model»', 'ключ «komnat_obyavl»'] or len(V.rules(p)[V.OSHIBKI]) == 2
    assert 'ключ «(файл)»' in V.rules(tmp_path / 'net.json')[V.OSHIBKI][0]
    p.write_text('{не json', encoding='utf-8')
    assert 'ключ «(файл)»' in V.rules(p)[V.OSHIBKI][0] and not V.vklyucheno(V.rules(p))
    p.write_text(json.dumps({'vtoroj_prohod': dict(V.DEFAULTS, enabled=True)}), encoding='utf-8')
    assert V.OSHIBKI not in V.rules(p) and V.vklyucheno(V.rules(p))
    assert V.OSHIBKI not in V.rules() and not V.vklyucheno(V.rules())  # с 07.12 ВЫКЛ (T-20261207-28, TG 4404)                                        # настоящий файл настроек в репо — без ошибок


def test_step_with_bad_settings_is_not_applied_and_says_so(fx, tmp_path):
    """Ошибка настроек → второй проход не применён, и это ЯВНАЯ строка в отчёте и счётчике, а не тихое умолчание; Claude не зовётся, файлы не тронуты."""
    p = tmp_path / 'r.json'
    p.write_text(json.dumps({'vtoroj_prohod': dict(V.DEFAULTS, enabled=True, pole_dolya='много', opechatka=1)}), encoding='utf-8')
    fx2 = fx
    fx2.ctx.runs_base = tmp_path / 'runs'
    before = fx2.state()
    res = fx2.go(r=V.rules(p))
    blk = res['etazhi']['vtorojProhod']
    assert blk['byl'] is False and blk['itog'] == 'nastroiki_oshibka' and blk['pochemu'].startswith('второй проход не применён: ошибка настроек')
    assert 'pole_dolya' in blk['pochemu'] and 'opechatka' in blk['pochemu'] and fx2.claude_calls == [] and fx2.state() == before
    strok = [json.loads(x) for x in (tmp_path / 'runs' / V.ITOGI_FILE).read_text(encoding='utf-8').splitlines()]
    assert strok[-1]['itog'] == 'nastroiki_oshibka' and 'pole_dolya' in strok[-1]['pochemu']


def test_off_does_nothing_not_even_a_file(fx):
    before = fx.state()
    ls = sorted(p.name for p in fx.opus.iterdir())
    res = fx.go(r=dict(V.DEFAULTS))
    assert res is fx.res and 'vtorojProhod' not in res['etazhi'] and fx.claude_calls == [] and fx.stages == []
    assert fx.state() == before and sorted(p.name for p in fx.opus.iterdir()) == ls and fx.ctx.t == {}


def test_mesto_reads_status_and_share_only_for_the_record():
    assert V.mesto(OV_GOOD) == {'status': 'легло', 'na_linii': 0.9} and V.mesto(None) == {'status': None, 'na_linii': None}
    assert V.mesto({'overlay_status': 'легло', 'на_линии': True})['na_linii'] is None            # bool — не число
    assert not hasattr(V, 'ocenka')                                                                # второй мерки «хороший» в модуле нет


def fake_zamena(monkeypatch, horoshij=True, seen=None, no_steny=False):
    """Подставной `zamena` для `mera_v3`: `steny_csv` и `ocenit` как у r4 (T-28); что получил `ocenit` — в `seen`."""
    def ocenit(plan, g, fit, status, nyneshnie, kind='floor_plan'):
        if seen is not None:
            seen.append({'plan': plan, 'shape': tuple(g.shape), 'fit': fit, 'status': status, 'klassy': nyneshnie, 'kind': kind})
        return {'mesto_verno': status == 'легло', 'sten_na_linii': 3, 'sten': 4, 'horoshij': horoshij, 'mera': 'В3'}
    monkeypatch.setitem(sys.modules, 'zamena', SimpleNamespace(steny_csv=lambda p: {} if no_steny else {'w1': 'на линии'}, ocenit=ocenit))


def test_mera_v3_passes_status_klassy_fit_and_kind_to_zamena_ocenit(fx, monkeypatch):
    seen = []
    fake_zamena(monkeypatch, horoshij=True, seen=seen)
    m = V.mera_v3(fx.opus / 'plan-clean.json', fx.sheet, fx.opus / 'overlay' / 'fit.json', OV_PART, fx.opus / 'overlay' / 'walls.csv', 'floor_plan')
    assert m['ocenka']['horoshij'] is True and m['ocenka']['mera'] == 'В3' and m['ocenka']['status'] == 'частично' and m['ocenka']['na_linii'] == 0.6
    assert m['klassy'] == {'w1': 'на линии'}
    s = seen[0]
    assert s['plan']['name'] == OLD_NAME and s['fit'] == FIT and s['status'] == 'частично' and s['klassy'] == {'w1': 'на линии'} and s['kind'] == 'floor_plan' and s['shape'] == (300, 400)


@pytest.mark.parametrize('what', ['no_module', 'no_fit', 'bad_horoshij', 'no_sheet'])
def test_mera_v3_refuses_when_in_doubt(fx, monkeypatch, what):
    seen = []
    fake_zamena(monkeypatch, horoshij='да' if what == 'bad_horoshij' else True, seen=seen)
    fit = None if what == 'no_fit' else fx.opus / 'overlay' / 'fit.json'
    sheet = fx.root / 'net-lista.png' if what == 'no_sheet' else fx.sheet
    if what == 'no_module':
        monkeypatch.setitem(sys.modules, 'zamena', None)
    with pytest.raises((ValueError, ImportError)):
        V.mera_v3(fx.opus / 'plan-clean.json', sheet, fit, OV_BAD, fx.opus / 'overlay' / 'walls.csv')


def test_sboj_codes_split_missing_module_from_a_broken_one():
    assert V.sboj(ModuleNotFoundError("No module named 'zamena'", name='zamena'))[0] == V.SBOJ_NET_MODULYA
    assert V.sboj(ModuleNotFoundError("No module named 'cv2'", name='cv2'))[0] == V.SBOJ_UPALO       # нет чужой зависимости — это сбой, не «модуля нет»
    assert V.sboj(AttributeError('reshit'))[0] == V.SBOJ_UPALO and V.sboj(ValueError('x'))[0] == V.SBOJ_UPALO


# ── НАСТОЯЩИЙ etazhi/zamena.py (T-28, влит в main f8dce3200): правило замены без подделки ─────────────────────────

def real_zamena(monkeypatch):
    monkeypatch.delitem(sys.modules, 'zamena', raising=False)                         # убрать подмены других тестов: берём модуль из etazhi/
    Z = V._zamena()
    assert Z.__file__.endswith('etazhi/zamena.py') and callable(Z.reshit) and callable(Z.ocenit)
    return Z


def kvartira_r4(name):
    """Планы — из тестов r4 (`kvartira`: 4×5 м, 2 комнаты, окна на стене a, дверь d_entrance), только с именем."""
    sys.path.insert(0, str(ROOT / 'tools' / 'floorplan' / 'etazhi' / 'tests'))
    import test_zamena as TZ
    return dict(TZ.kvartira(), name=name)


def ocenka_b3(horoshij, status):
    """Оценка в форме настоящего `zamena.ocenit` (метка В3, целые числа стен, вид листа)."""
    n = 9 if horoshij else 3
    return {'mera': 'В3', 'kind': 'floor_plan', 'status': status, 'horoshij': horoshij, 'mesto_verno': status == 'легло', 'sten_na_linii': n, 'sten': 10, 'na_linii': n / 10}


def mera_b3(fx):
    """Мерка в форме настоящей: нынешний — нехороший («не легло»), новый — хороший («легло»); классы стен — как у walls.csv."""
    def fn(plan_path, sheet, fit_path, ov, walls_csv, kind):
        new = json.loads(Path(plan_path).read_text(encoding='utf-8'))['name'] != OLD_NAME
        return {'ocenka': ocenka_b3(new, (ov or {}).get('overlay_status')), 'klassy': {w: 'на линии' for w in 'abcdp'}}
    return fn


def real_fx(tmp_path, new_area=(12.0, 8.0), vhod=True):
    fx = Fx(tmp_path, runs=True)
    fx.old, fx.new_plan, fx.fit_iz_mesta = kvartira_r4(OLD_NAME), kvartira_r4(NEW_NAME), True
    if new_area != (12.0, 8.0) or not vhod:
        import test_zamena as TZ
        fx.new_plan = dict(TZ.kvartira(area=new_area, vhod=vhod), name=NEW_NAME)
    (fx.opus / 'plan-clean.json').write_text(json.dumps(fx.old, ensure_ascii=False), encoding='utf-8')
    return fx


def test_real_zamena_bad_old_plus_good_new_is_replaced(tmp_path, monkeypatch):
    real_zamena(monkeypatch)
    fx = real_fx(tmp_path)
    res = fx.go(mera_fn=mera_b3(fx))
    blk = res['etazhi']['vtorojProhod']
    assert blk['itog'] == 'zamenen' and blk['pochemu'].startswith('заменён') and res['marker'] == 'new' and fx.opus_plan_name() == NEW_NAME
    kody_ = [p['kod'] for p in blk['proverki']]
    assert kody_[0] == V.POD_KOD and kody_[1:] == ['ne_3d', 'staryj_nehoroshij', 'novyj_horoshij', 'komnat', 'ploshchadi', 'masshtab', 'kontur', 'vhod', 'okna', 'komnatnost']      # проверки настоящего правила
    assert all(p['ok'] for p in blk['proverki'][1:]) and V.schetchik(fx.runs_base)['zamenen'] == 1


@pytest.mark.parametrize('what,part', [('no_entrance', 'vhod'), ('area', 'ploshchadi')])
def test_real_zamena_refuses_a_bad_new_plan_and_everything_comes_back(tmp_path, monkeypatch, what, part):
    real_zamena(monkeypatch)
    fx = real_fx(tmp_path, new_area=(12.0, 4.0) if what == 'area' else (12.0, 8.0), vhod=what != 'no_entrance')
    before = fx.state()
    res = fx.go(mera_fn=mera_b3(fx))
    blk = res['etazhi']['vtorojProhod']
    assert blk['itog'] == 'ostavlen' and blk['pochemu'].startswith('не заменён') and part in blk['pochemu'] and res['marker'] == 'old' and fx.state() == before
    assert V.schetchik(fx.runs_base)['ostavlen'] == 1 and V.schetchik(fx.runs_base)[V.SBOJ_UPALO] == 0      # решение правила, не сбой


def test_pasport_est_posle_vtorogo_prohoda_pri_zamene(tmp_path, monkeypatch):
    """T-18-pasport: установка БЕЗ `start` убирает pasport.json у нового итога — план со вторым проходом выпадал из зачёта. Второй проход передаёт `start/snap/sheet` (`try_polnyj.pasport_kw`):
    после «заменён» паспорт у итога есть."""
    import try_polnyj as TP
    real_zamena(monkeypatch)
    start = TP._snyat_start('test_pasport_vtoroj')
    assert start is not None
    monkeypatch.setattr(TP, '_START_ZADANIYA', start)
    fx = real_fx(tmp_path)
    TP._pasport().zapisat(fx.opus, snap=None, sheet=None, repo=None, start=start, ustanovka_put='obmen')      # паспорт первого прохода уже лежит в итоге
    fx.pre = sorted(fx.pre + ['pasport.json'])                                                     # как в бою: первая установка (с паспортом) была ДО снимка pre
    res = fx.go(mera_fn=mera_b3(fx))
    assert res['etazhi']['vtorojProhod']['itog'] == 'zamenen', res['etazhi']['vtorojProhod'].get('pochemu')
    assert (fx.opus / 'pasport.json').is_file(), 'паспорта нет — план выпал бы из зачёта'


def test_pasport_kw_pustoj_bez_starta_i_polnyj_so_startom(monkeypatch):
    import try_polnyj as TP
    ctx = type('C', (), {'snap': {'a': 1}, 'sheet': 'лист.png'})()
    monkeypatch.setattr(TP, '_START_ZADANIYA', None)
    assert TP.pasport_kw(ctx) == {}                                                                  # снимка нет — паспорта и так нет, подставные install без лишних аргументов
    monkeypatch.setattr(TP, '_START_ZADANIYA', {'k': 1})
    assert TP.pasport_kw(ctx) == {'start': {'k': 1}, 'snap': {'a': 1}, 'sheet': 'лист.png'}
    assert TP.pasport_kw(object()) == {'start': {'k': 1}, 'snap': None, 'sheet': None}


def test_real_zamena_refuses_the_foreign_measure_format_and_a_good_old_plan(monkeypatch):
    real_zamena(monkeypatch)
    star, nov = kvartira_r4(OLD_NAME), kvartira_r4(NEW_NAME)
    fit = {'scale_px_per_unit_cm': 1.0, 'shift_px': [10.0, 10.0], 'rot_deg': 0.0, 'rot_center_cm': None, 'flipy': False}
    mk = lambda plan, oc, **k: dict({'plan': plan, 'ocenka': oc, 'fit': fit, 'celostnost': [], 'klassy': {w: 'на линии' for w in 'abcdp'}, 'kind': 'floor_plan'}, **k)   # noqa: E731
    ok, pochemu, pr = V.pravilo_zameny(mk(star, ocenka_b3(False, 'не легло')), mk(nov, ocenka_b3(True, 'легло')), ON, '')
    assert ok is True and pochemu.startswith('заменён')
    ok, pochemu, pr = V.pravilo_zameny(mk(star, {'horoshij': False, 'status': 'не легло', 'na_linii': 0.3}), mk(nov, ocenka_b3(True, 'легло')), ON, '')       # оценка T-27 до совета 260
    assert ok is False and pochemu == 'не заменён: нет оценки В3' and pr[0]['kod'] == 'mera'
    ok, pochemu, pr = V.pravilo_zameny(mk(star, ocenka_b3(True, 'легло')), mk(nov, ocenka_b3(True, 'легло')), ON, '')
    assert ok is False and 'уже хороший' in pochemu
    ok, pochemu, pr = V.pravilo_zameny(mk(star, ocenka_b3(False, 'не легло'), kind='render_3d'), mk(nov, ocenka_b3(True, 'легло')), ON, '')
    assert ok is False and '3D' in pochemu


def test_real_zamena_listing_rooms_come_from_the_text(monkeypatch):
    real_zamena(monkeypatch)
    star, nov = kvartira_r4(OLD_NAME), kvartira_r4(NEW_NAME)
    mk = lambda plan, oc: {'plan': plan, 'ocenka': oc, 'fit': {'scale_px_per_unit_cm': 1.0, 'shift_px': [10.0, 10.0], 'rot_deg': 0.0, 'rot_center_cm': None, 'flipy': False}, 'celostnost': [], 'klassy': {w: 'на линии' for w in 'abcdp'}, 'kind': 'floor_plan'}   # noqa: E731
    ok, pochemu, pr = V.pravilo_zameny(mk(star, ocenka_b3(False, 'не легло')), mk(nov, ocenka_b3(True, 'легло')), ON, '5-комн. квартира')
    assert pr[-1]['kod'] == 'komnatnost' and isinstance(ok, bool)                       # текст объявления доходит до правила (имена комнат «1», «2» не читаются — «нет данных», не провал)


def test_real_module_missing_means_not_replaced(tmp_path, monkeypatch):
    fx = real_fx(tmp_path)
    monkeypatch.setitem(sys.modules, 'zamena', None)                                    # модуля нет
    res = fx.go(mera_fn=mera_b3(fx))
    blk = res['etazhi']['vtorojProhod']
    assert blk['itog'] == 'ostavlen' and blk['pochemu'].startswith('не заменён') and V.SBOJ_NET_MODULYA in [p['kod'] for p in blk['proverki']] and res['marker'] == 'old'


def test_mera_v3_output_is_accepted_by_the_real_reshit_gate(fx, monkeypatch):
    """`mera_v3` поверх НАСТОЯЩЕГО `zamena.ocenit` на пустом листе: оценка проходит `zamena.ocenka_v3_ok` (метка В3, булев horoshij, целые числа стен, вид листа) — иначе reshit отказал бы всегда."""
    Z = real_zamena(monkeypatch)
    plan = kvartira_r4(OLD_NAME)
    pp = fx.opus / 'plan-kv.json'
    pp.write_text(json.dumps(plan, ensure_ascii=False), encoding='utf-8')
    fp = fx.opus / 'fit-kv.json'
    fp.write_text(json.dumps({'scale_px_per_unit_cm': 1.0, 'shift_px': [10.0, 10.0], 'rot_deg': 0.0, 'rot_center_cm': None, 'flipy': False}), encoding='utf-8')
    m = V.mera_v3(pp, fx.sheet, fp, OV_PART, fx.opus / 'overlay' / 'net-walls.csv', 'floor_plan')       # замера стен нет — классов нет (в стенде walls.csv теперь есть, T-18)
    assert Z.ocenka_v3_ok(m['ocenka']) is True and m['ocenka']['status'] == 'частично' and m['klassy'] == {}


# ── когда НЕ трогаем ──────────────────────────────────────────────────────────────────────────────────────────────

def test_good_plan_is_not_touched(tmp_path):
    fx = Fx(tmp_path, ov_old=OV_GOOD)
    before = fx.state()
    res = fx.go()
    assert res is fx.res and fx.claude_calls == [] and fx.stages == [] and fx.state() == before
    assert res['etazhi']['vtorojProhod']['itog'] == 'ne_nuzhen' and res['etazhi']['vtorojProhod']['byl'] is False


def test_list_3d_is_not_touched(fx):
    before = fx.state()
    res = fx.go(list_3d=True)
    assert res is fx.res and fx.claude_calls == [] and fx.stages == [] and fx.state() == before
    assert 'лист — 3D' in res['etazhi']['vtorojProhod']['pochemu']


def test_no_daily_ceiling_31st_call_goes_through(tmp_path, monkeypatch):
    """Решение владельца TG 3713 (06.12 12:44): потолка вызовов в сутки НЕТ. 30 вызовов за сутки уже записано — 31-й идёт; ключа в умолчаниях и в файле настроек нет; счёт остаётся (статистика)."""
    zamena(monkeypatch, ok=True)
    fx = Fx(tmp_path, runs=True)
    for _ in range(30):
        V.zapisat_vyzov(fx.runs_base, 'J')
    assert V.sutki(fx.runs_base) == 30 and V.sutki(fx.runs_base, now=1e12) == 0       # старше суток не считаются
    assert 'max_v_sutki' not in V.DEFAULTS and 'max_v_sutki' not in V.rules() and 'max_v_sutki' not in json.loads(V.RULES_PATH.read_text(encoding='utf-8'))[V.KEY]
    res = fx.go()
    assert len(fx.claude_calls) == 1 and res['etazhi']['vtorojProhod']['itog'] == 'zamenen' and 'потолок' not in res['etazhi']['vtorojProhod']['pochemu']
    assert V.sutki(fx.runs_base) == 31                                                # 31-й вызов записан в статистику
    for _ in range(100):
        V.zapisat_vyzov(fx.runs_base, 'K')
    fx2 = Fx(tmp_path / 'ещё', runs=True)
    fx2.runs_base = fx.runs_base
    fx2.ctx.runs_base = fx.runs_base
    fx2.go()
    assert len(fx2.claude_calls) == 1 and V.sutki(fx.runs_base) == 132                # и 132-й тоже


def test_old_max_v_sutki_key_is_a_clear_error_with_reason_not_silent(tmp_path):
    """Старый файл настроек с `max_v_sutki` — понятная ошибка «ключ снят решением владельца TG 3713», а не молчаливый пропуск; шаг при этом не применяется и Claude не зовётся."""
    p = tmp_path / 'r.json'
    p.write_text(json.dumps({'vtoroj_prohod': dict(V.DEFAULTS, enabled=True, max_v_sutki=30)}), encoding='utf-8')
    r = V.rules(p)
    assert len(r[V.OSHIBKI]) == 1 and r[V.OSHIBKI][0].startswith('ключ «max_v_sutki»: ключ снят решением владельца TG 3713') and 'удалите ключ' in r[V.OSHIBKI][0]
    assert not V.vklyucheno(r) and 'max_v_sutki' not in {k for k in r if k != V.OSHIBKI}
    with pytest.raises(V.NastroikiError) as e:
        V.rules(p, strogo=True)
    assert 'max_v_sutki' in str(e.value) and 'TG 3713' in str(e.value)
    fx = Fx(tmp_path / 'z', runs=True)
    before = fx.state()
    res = fx.go(r=r)
    blk = res['etazhi']['vtorojProhod']
    assert blk['itog'] == 'nastroiki_oshibka' and 'max_v_sutki' in blk['pochemu'] and 'TG 3713' in blk['pochemu'] and fx.claude_calls == [] and fx.state() == before


# ── второй проход: вход Claude ────────────────────────────────────────────────────────────────────────────────────

def test_claude_gets_sheet_and_zoom_never_the_old_plan(fx, monkeypatch):
    zamena(monkeypatch)
    fx.go()
    assert len(fx.claude_calls) == 1
    content = fx.claude_calls[0]['message']['content']
    assert [c['type'] for c in content] == ['text', 'text', 'image', 'text', 'image']
    text = content[1]['text'] + content[3]['text']
    assert OLD_NAME not in json.dumps(fx.claude_calls, ensure_ascii=False)                  # старого плана в сообщении нет
    assert text == 'Picture 1Picture 2'
    base = V.bez_tochek((ROOT / ON['osnova']).read_text(encoding='utf-8'))                  # без строк «точек стен» первого прохода (T-20261207-16)
    assert content[0]['text'].startswith(base) and 'px' in content[0]['text']
    per = json.loads((fx.opus / 'vtoroj-prohod' / 'perehod.json').read_text(encoding='utf-8'))
    assert per['model'] == ON['model'] and per['effort'] == ON['effort'] and per['zadanie'] == [ON['osnova']] + ON['zadanie']
    assert (fx.opus / 'vtoroj-prohod' / '1.jpg').is_file() and (fx.opus / 'vtoroj-prohod' / '2.jpg').is_file()
    assert 'Listing of our apartment' not in content[0]['text']                              # данных объявления нет — строки нет


LINE = 'Listing of our apartment (Russian listing): number of living rooms (комнатность) — 2; total area — 54.3 m² (balconies and loggias usually not counted).'


@pytest.mark.parametrize('src', ['ctx', 'sajt', 'slova'])
def test_listing_line_added_when_rooms_and_area_known(fx, monkeypatch, src):
    zamena(monkeypatch)
    if src == 'ctx':
        fx.ctx.obyavlenie = 'комнат 2; общая 54,3 м²; жилая 30 м²; кухня 9 м²'                # строка `dlya_llm` объявления по ссылке
        res = fx.go()
    elif src == 'sajt':
        fx.ctx.sajt_text = '2-комн. квартира\nОбщая площадь 54.3 м²'
        res = fx.go()
    else:
        res = fx.go(listing_text='2-комнатная, общая площадь: 54,3 кв.м')
    text = fx.claude_calls[0]['message']['content'][0]['text']
    assert LINE in text and text.index(LINE) > text.index('Give the entrance door')           # после приписок, одна строка
    assert 'never add, drop or move walls just to match these numbers' in text
    assert text.count('Listing of our apartment') == 1
    blk = res['etazhi']['vtorojProhod']
    assert blk['obyavlenie'] == {'stroka': True, 'pochemu': ''}


@pytest.mark.parametrize('lt,miss', [('', 'комнатность'), ('Общая площадь 54 м²', 'комнатность'), ('3-комн. квартира', 'общая площадь'), ('Студия, общая площадь 25 м²', 'комнатность')])
def test_listing_line_absent_without_data_reason_in_result(fx, monkeypatch, lt, miss):
    zamena(monkeypatch)
    res = fx.go(listing_text=lt)
    text = fx.claude_calls[0]['message']['content'][0]['text']
    assert 'Listing of our apartment' not in text
    blk = res['etazhi']['vtorojProhod']
    assert blk['obyavlenie']['stroka'] is False and miss in blk['obyavlenie']['pochemu']


def test_dannye_obyavleniya_parsing():
    d = V.dannye_obyavleniya('комнат 3; общая 78,5 м²; жилая 45 м²')
    assert (d['komnat'], d['ploshchad'], d['pochemu']) == (3, 78.5, '')
    assert V.dannye_obyavleniya('1-комн. кв., общая площадь 38.2 кв.м')['komnat'] == 1
    assert V.dannye_obyavleniya('Общая площадь 40 м², жилая 20 м²', '2к квартира')['ploshchad'] == 40.0
    assert V.dannye_obyavleniya('общая площадь 50 м² / общая площадь 80 м²')['ploshchad'] is None        # две разные — неясно, какая
    assert V.dannye_obyavleniya('комнат студия; общая 25 м²')['komnat'] is None


def test_sheet_is_buyers_original(fx, monkeypatch):
    zamena(monkeypatch)
    fx.go()
    per = json.loads((fx.opus / 'vtoroj-prohod' / 'perehod.json').read_text(encoding='utf-8'))
    assert per['sheet_px'] == [400, 300]                                                       # лист покупателя plans/<sid>/plan.png, рамка — в его пикселях
    x0, y0, x1, y1 = per['oblast']
    assert 0 <= x0 < x1 <= 400 and 0 <= y0 < y1 <= 300


def test_oblast_whole_sheet_for_not_laid_else_frame_plus_40(fx):
    W_H = (400, 300)
    box, vid, why = V.oblast(fx.old, FIT, W_H, 'не легло', ON)
    assert box == (0, 0, 400, 300) and vid == 'ves_list' and 'не легло' in why
    box, vid, _ = V.oblast(fx.old, FIT, W_H, 'частично', ON)            # стены на листе x 30…230, y 20…170; поле 0,4 × 200 = 80
    assert vid == 'ramka' and box == (0, 0, 311, 251)
    box, vid, _ = V.oblast(fx.old, FIT, W_H, 'частично', dict(ON, pole_dolya=0.1))
    assert box == (10, 0, 251, 191)                                     # порог 40 % — в json, не в коде
    assert V.oblast(fx.old, dict(FIT, rot_deg=3.0), W_H, 'частично', ON)[1] == 'ves_list'     # привязка с поворотом — безопаснее весь лист
    assert V.oblast(fx.old, None, W_H, 'частично', ON)[1] == 'ves_list'
    assert V.oblast(fx.old, FIT, W_H, 'частично', dict(ON, ves_list_statusy=['частично']))[1] == 'ves_list'


def test_partial_status_sends_frame_not_whole_sheet(tmp_path, monkeypatch):
    zamena(monkeypatch)
    fx = Fx(tmp_path, ov_old=OV_PART)
    fx.go()
    assert fx.itog()['oblast'] == 'ramka'
    per = json.loads((fx.opus / 'vtoroj-prohod' / 'perehod.json').read_text(encoding='utf-8'))
    assert per['oblast'] == [0, 0, 311, 251]


def test_perevesti_round_trip_keeps_the_fit():
    per = {'sheet_px': [400, 300], 'oblast': [20, 10, 320, 260], 'k': [3.1, 3.1]}
    plan = mkplan()
    raw = raw_otvet(plan, per)
    new, fit, razn = V.perevesti(raw, per)
    assert new['units'] == 'm' and 'px_per_m' not in new and razn == 0
    for a, b in zip(new['levels'][0]['walls'], plan['levels'][0]['walls']):
        assert a['from'] == pytest.approx(b['from'], abs=2e-3) and a['to'] == pytest.approx(b['to'], abs=2e-3)
    assert new['levels'][0]['openings'][0]['width'] == pytest.approx(0.9, abs=2e-3)
    assert fit['scale_px_per_unit_cm'] == pytest.approx(FIT['scale_px_per_unit_cm'], rel=1e-5)
    assert fit['shift_px'] == pytest.approx(FIT['shift_px'], abs=0.01) and fit['flipy'] is False and fit['rot_deg'] == 0.0
    for bad in (dict(raw, units='m'), dict(raw, px_per_m=0), {k: v for k, v in raw.items() if k != 'px_per_m'}):
        with pytest.raises((ValueError, KeyError)):
            V.perevesti(bad, per)


# ── отбор нехороших мерой В3 (совет 260 § 1) ──────────────────────────────────────────────────────────────────────

def test_selection_is_by_b3_not_by_share_on_line(tmp_path, monkeypatch):
    zamena(monkeypatch)
    kazan = Fx(tmp_path / 'k', ov_old={'overlay_status': 'легло', 'на_линии': 0.727})              # как 035-kazan: на линии 0,727, но по В3 хороший
    before = kazan.state()
    res = kazan.go(mera_fn=kazan.mera(horoshij={'old': True}))
    blk = res['etazhi']['vtorojProhod']
    assert kazan.claude_calls == [] and kazan.stages == [] and kazan.state() == before and blk['itog'] == 'ne_nuzhen' and blk['byl'] is False and 'по В3' in blk['pochemu']
    bad = Fx(tmp_path / 'b', ov_old=OV_GOOD)                                                          # «легло» и на линии 0,9, но по В3 нехороший → второй проход
    res = bad.go(mera_fn=bad.mera(horoshij={'old': False, 'new': True}))
    assert len(bad.claude_calls) == 1 and res['etazhi']['vtorojProhod']['byl'] is True


def test_old_and_new_are_measured_by_the_same_function_on_buyers_sheet(fx, monkeypatch):
    zamena(monkeypatch)
    fx.go()
    old, new = fx.mera_calls
    assert (old['who'], new['who']) == ('old', 'new') and old['sheet'] == new['sheet'] == fx.sheet and old['kind'] == new['kind'] == 'floor_plan'
    assert old['ov'] == OV_BAD and new['ov'] == OV_GOOD                                               # статус места — у каждого плана свой, из его overlay.json
    assert old['walls'] == new['walls'] == fx.opus / 'overlay' / 'walls.csv'                          # у нового — после install, у нынешнего — до


def test_reshit_gets_b3_form_fit_klassy_kind(fx, monkeypatch):
    seen = []
    zamena(monkeypatch, ok=True, seen=seen)
    res = fx.go()
    assert res['etazhi']['vtorojProhod']['itog'] == 'zamenen'                                         # строгая подделка r4 приняла форму: метка В3, булев horoshij, fit, klassy, kind
    old, new, _p, _t = seen[0]
    assert old['ocenka']['mera'] == new['ocenka']['mera'] == 'В3' and old['kind'] == new['kind'] == 'floor_plan'
    assert old['fit'] == FIT and new['fit'] == {'shift_px': [3, 4], 'scale_px_per_unit_cm': 0.6}      # привязка каждого плана — своя
    assert old['klassy']['marker'] == 'old' and new['klassy']['marker'] == 'new'
    assert old['ocenka']['status'] == 'не легло' and new['ocenka']['status'] == 'легло'


def test_stub_rule_refuses_a_foreign_measure_format(fx, monkeypatch):
    """Оценка не в форме В3 (как у прежней мерки: horoshij/status/na_linii без метки) → правило отказывает, а не считает старый «пустым нехорошим»."""
    zamena(monkeypatch, ok=True)
    def mera(plan_path, sheet, fit_path, ov, walls_csv, kind):
        return {'ocenka': {'horoshij': (ov or {}).get('overlay_status') == 'легло', 'status': (ov or {}).get('overlay_status'), 'na_linii': 0.9}, 'klassy': {}}      # формат T-27 до совета 260
    res = fx.go(mera_fn=mera)
    blk = res['etazhi']['vtorojProhod']
    assert res['marker'] == 'old' and blk['itog'] == 'ostavlen' and 'нет оценки В3' in blk['pochemu']


@pytest.mark.parametrize('exc,kod', [(ModuleNotFoundError("No module named 'zamena'", name='zamena'), V.SBOJ_NET_MODULYA), (ValueError('нет привязки'), V.SBOJ_UPALO)])
def test_old_measure_failure_leaves_plan_alone_no_claude_call_and_is_counted(tmp_path, monkeypatch, exc, kod):
    zamena(monkeypatch)
    fx = Fx(tmp_path, runs=True)
    before = fx.state()
    res = fx.go(mera_fn=fx.mera(boom={'old': exc}))
    blk = res['etazhi']['vtorojProhod']
    assert res is fx.res and fx.claude_calls == [] and fx.stages == [] and fx.state() == before and V.sutki(fx.runs_base) == 0      # Claude не звали, потолок не тронут
    assert blk['itog'] == 'ostavlen' and blk['byl'] is False and 'мерка В3 нынешнего плана' in blk['pochemu'] and [p['kod'] for p in blk['proverki']] == [kod]
    assert V.schetchik(fx.runs_base)[kod] == 1


def test_new_measure_failure_rolls_back_and_is_counted(tmp_path, monkeypatch):
    zamena(monkeypatch, ok=True)
    fx = Fx(tmp_path, runs=True)
    before = fx.state()
    res = fx.go(mera_fn=fx.mera(boom={'new': ValueError('нет привязки')}))
    blk = res['etazhi']['vtorojProhod']
    assert res['marker'] == 'old' and fx.state() == before and blk['itog'] == 'ostavlen' and 'мерка В3 нового плана' in blk['pochemu']
    assert kody(blk) == [V.SBOJ_UPALO] and V.schetchik(fx.runs_base)[V.SBOJ_UPALO] == 1


# ── подтяжка НОВОГО плана — ДО мерки и решения (T-30; решение директора 06.12), под своим выключателем ─────────────

POD = 'ПОСЛЕ-ПОДТЯЖКИ'
ON_POD = dict(ON, podtyazhka_novogo=True)


def kody(blk):
    """Коды проверок результата без справки про подтяжку."""
    return [p['kod'] for p in blk['proverki'] if p['kod'] != V.POD_KOD]


def _podtyazhka(fx, calls, boom=False):
    def fn(ctx, col2, res2, itog):
        calls.append({'izmereno_do': len(fx.mera_calls), 'plan': json.loads(Path(col2['plan']).read_text(encoding='utf-8'))['name']})
        if boom:
            raise RuntimeError('подтяжка упала')
        (fx.opus / 'plan-clean.json').write_text(json.dumps(mkplan(POD, rooms=3), ensure_ascii=False), encoding='utf-8')     # новый план после подтяжки (и замер места заново — у r5)
        return col2, dict(res2, tyanuli=True)
    return fn


@pytest.mark.parametrize('ok,marker,itog', [(True, 'new', 'zamenen'), (False, 'old', 'ostavlen')])
def test_podtyazhka_runs_on_the_new_plan_before_measure_and_decision(fx, monkeypatch, ok, marker, itog):
    seen, calls = [], []
    zamena(monkeypatch, ok=ok, seen=seen)
    res = fx.go(r=ON_POD, podtyazhka_fn=_podtyazhka(fx, calls))
    assert calls == [{'izmereno_do': 1, 'plan': NEW_NAME}]                                            # к подтяжке измерен только нынешний; ей отдан НОВЫЙ план (после повторной сборки)
    assert [m['who'] for m in fx.mera_calls] == ['old', 'new']
    old, new, _p, _t = seen[0]
    assert old['plan']['name'] == OLD_NAME and new['plan']['name'] == POD                              # нынешний — готовый, как был; reshit видит новый ПОСЛЕ подтяжки
    assert res['marker'] == marker and res['etazhi']['vtorojProhod']['itog'] == itog
    assert res['etazhi']['vtorojProhod']['proverki'][0] == {'kod': 'podtyazhka_novogo', 'ok': True, 'tekst': 'новый план — после подтяжки с защитой'}
    assert fx.itog()['podtyazhka'] == 'новый план — после подтяжки с защитой'
    assert (res.get('tyanuli') is True) == (itog == 'zamenen')                                         # заменили — взят результат подтяжки; нет — первый вариант целиком


@pytest.mark.parametrize('how', ['off', 'no_fn'])
def test_no_podtyazhka_is_marked_in_checks_and_itog(fx, monkeypatch, how):
    zamena(monkeypatch, ok=True)
    calls = []
    if how == 'off':
        res = fx.go(r=ON, podtyazhka_fn=_podtyazhka(fx, calls))                                       # выключатель не включён — функцию не зовём
    else:
        res = fx.go(r=ON_POD)                                                                         # включён, а шага ещё нет
    assert calls == [] and res['etazhi']['vtorojProhod']['itog'] == 'zamenen'
    assert res['etazhi']['vtorojProhod']['proverki'][0] == {'kod': 'podtyazhka_novogo', 'ok': False, 'tekst': 'нет подтяжки нового плана'}
    assert fx.itog()['podtyazhka'] == 'нет подтяжки нового плана'


def test_podtyazhka_not_called_for_3d_or_good_plan(tmp_path, monkeypatch):
    zamena(monkeypatch)
    calls = []
    fx3 = Fx(tmp_path / 'x3')
    fx3.go(r=ON_POD, podtyazhka_fn=_podtyazhka(fx3, calls), list_3d=True)
    fg = Fx(tmp_path / 'xg', ov_old=OV_GOOD)
    fg.go(r=ON_POD, podtyazhka_fn=_podtyazhka(fg, calls))
    assert calls == []


def test_podtyazhka_crash_keeps_first_plan_no_decision_counted(tmp_path, monkeypatch):
    seen, calls = [], []
    zamena(monkeypatch, ok=True, seen=seen)
    fx = Fx(tmp_path, runs=True)
    before = fx.state()
    res = fx.go(r=ON_POD, podtyazhka_fn=_podtyazhka(fx, calls, boom=True))
    blk = res['etazhi']['vtorojProhod']
    assert res['marker'] == 'old' and fx.state() == before and blk['itog'] == 'ostavlen' and 'подтяжка нового плана упала' in blk['pochemu']
    assert seen == [] and [m['who'] for m in fx.mera_calls] == ['old']                                # ни мерки нового, ни решения: подтяжка упала на полпути
    assert [p['kod'] for p in blk['proverki']] == [V.SBOJ_UPALO] and V.schetchik(fx.runs_base)[V.SBOJ_UPALO] == 1 and fx.itog()['podtyazhka'] == 'подтяжка упала'


# ── второй проход: замена и откат ─────────────────────────────────────────────────────────────────────────────────

def test_better_new_plan_replaces_and_old_traces_are_moved_aside(fx, monkeypatch):
    seen = []
    zamena(monkeypatch, ok=True, seen=seen)
    res = fx.go(listing_text='2-комн. квартира')
    assert res['marker'] == 'new' and fx.opus_plan_name() == NEW_NAME
    assert fx.stages == ['redraw'] and fx.stale_seen == [False]                         # резерва старого плана на дороге повторной сборки не было
    assert (fx.opus / 'vtoroj-prohod' / 'pervyj-sled' / 'plan-clean.do-pravil.json').is_file()       # он убран переименованием, не удалён
    assert json.loads((fx.opus.with_name('opus.pervyj') / 'plan-clean.json').read_text(encoding='utf-8'))['name'] == OLD_NAME        # первый вариант цел
    blk = res['etazhi']['vtorojProhod']
    assert blk['byl'] is True and blk['itog'] == 'zamenen' and blk['pochemu'] == 'правило r4: да' and blk['oblast'] == 'ves_list' and blk['sec'] >= 0
    assert blk['proverki'][1:] == [{'kod': 'v3', 'ok': True, 'tekst': 'правило r4: да'}] and fx.itog()['itog'] == 'zamenen'
    old, new, pravila, listing = seen[0]
    assert old['plan']['name'] == OLD_NAME and new['plan']['name'] == NEW_NAME and old['ocenka']['horoshij'] is False and new['ocenka']['horoshij'] is True
    assert pravila['enabled'] is True and listing == '2-комн. квартира'
    assert fx.ctx.t.get('vtoroj_prohod') is not None


@pytest.mark.parametrize('mode', ['no_module', 'says_no', 'boom'])
def test_not_better_keeps_first_everything_comes_back(fx, monkeypatch, mode):
    before = fx.state()
    if mode == 'no_module':
        monkeypatch.setitem(sys.modules, 'zamena', None)                                 # модуля правила (r4) нет — заглушка: не заменять
    else:
        zamena(monkeypatch, ok=False, why='новый хуже по площадям', boom=(mode == 'boom'))
    res = fx.go()
    assert res is fx.res and res['marker'] == 'old'
    blk = res['etazhi']['vtorojProhod']
    assert blk['byl'] is True and blk['itog'] == 'ostavlen' and blk['pochemu'].startswith('не заменён')
    assert {'no_module': 'zamena.py', 'says_no': 'площадям', 'boom': 'упало'}[mode] in blk['pochemu']
    after = fx.state()
    assert after == before                                                              # opus, out/, ярлык листа, ruki.json — как до второго прохода
    assert fx.opus_plan_name() == OLD_NAME and fx.stages == ['redraw'] and len(fx.claude_calls) == 1


def _modul_bez_reshit(monkeypatch):
    import types
    monkeypatch.setitem(sys.modules, 'zamena', types.ModuleType('zamena'))             # модуль есть, функции reshit нет (стык с T-28: proverki/reshenie)


@pytest.mark.parametrize('mode', ['no_attr', 'boom', 'no_module'])
def test_rule_failure_is_visible_in_checks_and_counter(tmp_path, monkeypatch, mode):
    fx = Fx(tmp_path, runs=True)
    if mode == 'no_attr':
        _modul_bez_reshit(monkeypatch)
    elif mode == 'boom':
        zamena(monkeypatch, ok=False, boom=True)
    else:
        monkeypatch.setitem(sys.modules, 'zamena', None)
    res = fx.go()
    blk = res['etazhi']['vtorojProhod']
    kod = {'no_attr': V.SBOJ_UPALO, 'boom': V.SBOJ_UPALO, 'no_module': V.SBOJ_NET_MODULYA}[mode]
    assert res['marker'] == 'old' and blk['itog'] == 'ostavlen' and blk['pochemu'].startswith('не заменён')
    assert kody(blk) == [kod] and blk['proverki'][-1]['ok'] is False
    if mode == 'no_attr':
        assert 'правило замены упало: AttributeError' in blk['pochemu']
    c = V.schetchik(fx.runs_base)
    assert c[kod] == 1 and c['ostavlen'] == 1 and c['zamenen'] == 0 and sum(c.values()) == 2


def test_counter_counts_every_outcome_and_sums(tmp_path, monkeypatch):
    fx = Fx(tmp_path, runs=True)
    zamena(monkeypatch, ok=True)
    fx.go()
    c = V.schetchik(fx.runs_base)
    assert c == {'zamenen': 1, 'ostavlen': 0, 'ne_nuzhen': 0, V.SBOJ_UPALO: 0, V.SBOJ_NET_MODULYA: 0}
    fx2 = Fx(tmp_path / 'g', runs=True, ov_old=OV_GOOD)                                  # хороший план — «не нужен», тоже в счётчике
    fx2.go()
    assert V.schetchik(fx2.runs_base)['ne_nuzhen'] == 1
    assert V.schetchik(tmp_path / 'net-takoj-papki') == {'zamenen': 0, 'ostavlen': 0, 'ne_nuzhen': 0, V.SBOJ_UPALO: 0, V.SBOJ_NET_MODULYA: 0}


@pytest.mark.parametrize('how,part', [('silent', 'не ответил'), ('junk', 'не разобран'), ('noscheme', 'не по схеме'), ('mesto', 'по привязке вырезки'), ('obychnyj', 'счёт нового плана'),
                                      ('sborka', 'сбой шага')])
def test_any_failure_keeps_first_and_job_does_not_fail(fx, monkeypatch, how, part):
    zamena(monkeypatch, ok=True)                                                         # даже если правило сказало бы «да» — до него не доходит или сборка падает
    before = fx.state()
    kw = {}
    if how in ('silent', 'junk', 'noscheme'):
        kw['zapusk'] = fx.zapusk(how)
    elif how in ('mesto', 'obychnyj'):
        kw['polnyj'] = fx.polnyj(fail_on=how)
    else:
        kw['peresobrat'] = fx.peresobrat(boom=True)
    res = fx.go(**kw)
    assert res is fx.res and res['marker'] == 'old' and part in res['etazhi']['vtorojProhod']['pochemu'] and res['etazhi']['vtorojProhod']['itog'] == 'ostavlen'
    assert fx.state() == before and fx.opus_plan_name() == OLD_NAME


def test_each_call_is_counted(tmp_path, monkeypatch):
    zamena(monkeypatch)
    fx = Fx(tmp_path, runs=True)
    fx.go()
    assert V.sutki(fx.runs_base) == 1


def test_zapusk_never_raises_without_claude(monkeypatch):
    def boom(*a, **k):
        raise FileNotFoundError('claude')
    out = V.zapusk({'type': 'user'}, ON, run=boom)
    assert out['tekst'] == '' and out['oshibka']                                          # нет программы / ворота лимита — причина строкой, не исключение


# ── подключение к цепочке задания ─────────────────────────────────────────────────────────────────────────────────

def test_stage_lists_agree_worker_contract_migration():
    wsrc = (ROOT / 'tools' / 'floorplan' / 'worker.py').read_text(encoding='utf-8')
    wstages = re.findall(r"'([a-z]+)'", re.search(r'^STAGES = \(([^)]*)\)', wsrc, re.M).group(1))
    contract = (ROOT / 'contracts' / 'trial.ts').read_text(encoding='utf-8')
    enum = re.search(r'export const trialStage = z\.enum\(\[([^\]]*)\]\)', contract).group(1)
    ts_stages = re.findall(r'"([a-z]+)"', enum)
    assert wstages == ['raster', 'labels', 'walls', 'repair', 'verify', 'redraw', 'export'] and ts_stages == ['queued'] + wstages + ['done']
    sql = (ROOT / 'db' / 'init' / '056-trial-stage-vtoroj.sql').read_text(encoding='utf-8')
    live = '\n'.join(ln for ln in sql.splitlines() if not ln.lstrip().startswith('--'))
    assert re.findall(r"'([a-z]+)'", live) == ts_stages
    assert 'drop table' not in live.lower() and 'delete' not in live.lower() and 'truncate' not in live.lower()      # только расширение списка стадий


def test_chain_wiring_after_build_result_off_by_default():
    src = (ROOT / 'tools' / 'floorplan' / 'try_etazhi.py').read_text(encoding='utf-8')
    c = src.index("stage('verify' if vt_on else 'export')")
    a, b = src.index('res = build_result(ctx, col, l5, person)', c), src.index("chain.get('vtoroj_prohod', VT.step)")
    assert c < a < b and "'agent' not in chain" in src[src.index('vt_r = '):src.index('vt_r = ') + 200]
    assert 'pre=pre_opus' in src[b:b + 400]


def _chain_run(tmp_path, monkeypatch, extra):
    import test_try_etazhi as T
    from PIL import Image
    monkeypatch.setenv('TRIAL_ETAZHI_PY', sys.executable)
    sheet = tmp_path / 'in.png'
    Image.new('RGB', (400, 300), 'white').save(sheet)
    a = T.job_args(tmp_path, sheet)
    chain = dict(T.fake_chain(tmp_path), **extra)
    return a, chain, Path(a.workdir)


def test_run_job_off_by_default_hook_not_called_no_new_stages(tmp_path, monkeypatch):
    import try_etazhi as te
    called = []
    a, chain, wd = _chain_run(tmp_path, monkeypatch, {'vtoroj_prohod': lambda *x, **k: called.append(1)})        # подмена агента → правила файла не читаются: выкл
    assert te.run_job(a, chain) == 0 and called == []
    res = json.loads((wd / 'result.json').read_text(encoding='utf-8'))
    assert 'vtorojProhod' not in res['etazhi'] and 'vtoroj_prohod' not in res['timings'] and (wd / 'stage').read_text() == 'export'
    called2 = []
    (tmp_path / 'b').mkdir()
    a2, chain2, wd2 = _chain_run(tmp_path / 'b', monkeypatch, {'vtoroj_rules': dict(V.DEFAULTS), 'vtoroj_prohod': lambda *x, **k: called2.append(1)})   # правила есть, но выкл
    assert te.run_job(a2, chain2) == 0 and called2 == [] and (wd2 / 'stage').read_text() == 'export'


def test_run_job_on_calls_hook_with_verify_stage_and_working_rebuild(tmp_path, monkeypatch):
    import try_etazhi as te
    seen = {}

    def hook(ctx, col, res, peresobrat, **kw):
        seen['stage'] = (Path(ctx.wd) / 'stage').read_text()
        seen['pre'] = kw['pre']
        seen['kw'] = sorted(kw)
        col2, res2 = peresobrat()                                                         # повторная сборка работает на тех же файлах, не падает
        seen['same_marker'] = res2['etazhi']['reader'] == res['etazhi']['reader']
        return dict(res, marker='from-hook')
    a, chain, wd = _chain_run(tmp_path, monkeypatch, {'vtoroj_rules': dict(ON), 'vtoroj_prohod': hook})
    assert te.run_job(a, chain) == 0
    assert seen['stage'] == 'verify' and seen['same_marker'] is True and 'plan-clean.json' in seen['pre'] and 'podtyazhka.json' not in seen['pre']
    assert seen['kw'] == ['list_3d', 'listing_text', 'pre', 'r']
    res = json.loads((wd / 'result.json').read_text(encoding='utf-8'))
    assert res['marker'] == 'from-hook' and (wd / 'stage').read_text() == 'export' and not (wd / 'error.json').exists()


@pytest.mark.parametrize('beda', ['neverniy_tip', 'neizvestnyj_klyuch', 'bityj_json'])
def test_run_job_s_bitymi_nastrojkami_ne_molchit_prichina_v_rezultate_i_zhurnale_model_ne_zvana(tmp_path, monkeypatch, capsys, beda):
    """Astra (блокер): ошибка в НАСТОЯЩЕМ try-vtoroj-prohod.json, цепочка — `run_job()` целиком (не `step()` напрямую): второй проход не применён, но причина с именем ключа — в result.json (`etazhi.vtorojProhod`),
    в счётчике результатов и в журнале задания; модель (агент второго прохода) не зовётся; стадии и сборка как при выкл."""
    import try_etazhi as te
    real = json.loads(V.RULES_PATH.read_text(encoding='utf-8'))
    bad = tmp_path / 'try-vtoroj-prohod.json'
    if beda == 'bityj_json':
        bad.write_text('{"vtoroj_prohod": {"enabled": true,', encoding='utf-8')
    else:
        blk = dict(real['vtoroj_prohod'], enabled=True)
        if beda == 'neverniy_tip':
            blk['max_v_sutki'] = 'много'
        else:
            blk['kakoj_to_novyj_klyuch'] = 1
        bad.write_text(json.dumps(dict(real, vtoroj_prohod=blk), ensure_ascii=False), encoding='utf-8')
    rules = V.rules(bad)
    assert V.OSHIBKI in rules and not V.vklyucheno(rules)                                  # настоящий загрузчик: ошибка, второй проход «выключен» — ровно то, что раньше глушило шаг
    called = []
    a, chain, wd = _chain_run(tmp_path, monkeypatch, {'vtoroj_rules': rules, 'vtoroj_zapusk': lambda *x, **k: called.append(1)})
    assert te.run_job(a, chain) == 0 and called == []
    res = json.loads((wd / 'result.json').read_text(encoding='utf-8'))
    blk = res['etazhi'][V.RES_KEY]
    assert blk['byl'] is False and blk['itog'] == 'nastroiki_oshibka' and 'ошибка настроек' in blk['pochemu'] and (wd / 'stage').read_text() == 'export'
    if beda == 'neverniy_tip':
        assert 'max_v_sutki' in blk['pochemu']
    elif beda == 'neizvestnyj_klyuch':
        assert 'kakoj_to_novyj_klyuch' in blk['pochemu']
    zhurnal = capsys.readouterr().out
    assert 'второй проход не применён' in zhurnal and 'ошибка настроек' in zhurnal


# ── В3 первого плана — по состоянию итога (T-20261206-18, Д2; загрузчик r1 `etazhi/sostoyanie.py`) ───────────────────────────

KAZAN_FIX = Path(__file__).resolve().parent / 'fixtures' / 'sostoyanie_kazan14137580' / 'opus'


def _kazan_papka(tmp_path, zamer_svoj: bool):
    """настоящий итог kazan-14137580 (T-20261206-12): план после пластилина, привязка `fit-ruki.json`, принятый поиск формы (`poisk-formy/{fit-g2.json,list-poisk.png}`); в настоящей папке замер СТАРШЕ плана
    (walls.csv не пересчитали после поиска формы, Д1) — `zamer_svoj=True` ставит времена так, как будто замер посчитан после входов."""
    import shutil
    from PIL import Image
    opus = tmp_path / 'run' / 'try-K' / 'opus'
    shutil.copytree(KAZAN_FIX, opus)
    t0 = 1_780_000_000 * 10**9
    for p in opus.rglob('*'):
        if p.is_file():
            os.utime(p, ns=(t0,) * 2)
    for p in (opus / 'overlay.json', opus / 'overlay' / 'walls.csv'):
        os.utime(p, ns=((t0 + 60 * 10**9) if zamer_svoj else (t0 - 600 * 10**9),) * 2)
    sheet = tmp_path / 'plans' / 'try-K' / 'plan.png'
    sheet.parent.mkdir(parents=True)
    Image.new('RGB', (300, 200), 'white').save(sheet)
    os.utime(sheet, ns=(t0,) * 2)
    ctx = SimpleNamespace(wd=tmp_path / 'wd', root=tmp_path, plans=tmp_path / 'plans', run=tmp_path / 'run', sid='try-K', opus=opus, sheet=sheet)
    return ctx, opus


def test_v3_pervogo_plana_merit_po_fit_ruki_i_vypryamlennomu_listu_kazan_14137580(tmp_path):
    """Входы мерки В3 первого плана — привязка на листе плана (`poisk-formy/fit-g2.json`, а не `overlay/fit.json`, которую брал `col['fit']`) и ВЫПРЯМЛЕННЫЙ лист (`list-poisk.png`, а не исходный);
    замер — тот, что посчитан для этого состояния. −контроль: до T-18 шаг брал `overlay/fit.json` и исходный лист."""
    ctx, opus = _kazan_papka(tmp_path, zamer_svoj=True)
    plan_p, sheet, fit, ov, walls = V.vhod_pervogo(ctx, {'plan': opus / 'plan-clean.json', 'fit': opus / 'overlay' / 'fit.json'}, opus)
    assert Path(plan_p) == opus / 'plan-clean.json' and Path(sheet) == opus / 'poisk-formy' / 'list-poisk.png' and Path(walls) == opus / 'overlay' / 'walls.csv'
    g2 = json.loads((opus / 'poisk-formy' / 'fit-g2.json').read_text(encoding='utf-8'))
    star = json.loads((opus / 'overlay' / 'fit.json').read_text(encoding='utf-8'))
    assert fit == g2 and fit != star and isinstance(ov, dict) and ov.get('overlay_status') == json.loads((opus / 'overlay.json').read_text(encoding='utf-8')).get('overlay_status')


def test_v3_pervogo_plana_chuzhoj_zamer_ne_prinimaetsya_kazan_14137580(tmp_path):
    """В настоящей папке `walls.csv` старше плана — это замер ДРУГОГО плана: В3 не считается по его стенам (ValueError с причиной), шаг «не трогает» и пишет причину; это не ноль и не «плохо»."""
    ctx, opus = _kazan_papka(tmp_path, zamer_svoj=False)
    with pytest.raises(ValueError, match='замер не посчитан для этого состояния'):
        V.vhod_pervogo(ctx, {'plan': opus / 'plan-clean.json'}, opus)


def test_ustarel_zamer_eto_ne_izmereno_a_ne_ploho_v3_ne_schitaetsya(tmp_path, fx, monkeypatch):
    """Отчёт r4 T-16: сборка пометила замер `ustarel` (перемер после поиска формы не вышел) — В3 не читает прежние числа как итоговые: ValueError «замер устарел: причина» → шаг «не трогаем» / «не заменён», это не ноль.
    −контроль: тот же замер без флага считается."""
    fake_zamena(monkeypatch, horoshij=True, seen=[])
    walls = fx.opus / 'overlay' / 'walls.csv'
    ok = V.mera_v3(fx.opus / 'plan-clean.json', fx.sheet, fx.opus / 'overlay' / 'fit.json', OV_PART, walls)
    assert ok['ocenka']['horoshij'] is True
    with pytest.raises(ValueError, match='замер устарел: перемер не вышел'):
        V.mera_v3(fx.opus / 'plan-clean.json', fx.sheet, fx.opus / 'overlay' / 'fit.json', dict(OV_PART, ustarel=True, ustarel_prichina='перемер не вышел'), walls)
    ctx, opus = _kazan_papka(tmp_path / 'k', zamer_svoj=True)
    col = {'plan': opus / 'plan-clean.json', 'overlay': {'ustarel': True, 'ustarel_prichina': 'перемер не вышел'}}
    with pytest.raises(ValueError, match='замер устарел: перемер не вышел'):
        V.vhod_pervogo(ctx, col, opus)
    V.vhod_pervogo(ctx, {'plan': opus / 'plan-clean.json', 'overlay': {}}, opus)                 # без флага — входы собираются


def test_v3_pervogo_plana_s_pechatyu_sostoyaniya_sudit_po_heshu_a_ne_po_vremeni_kazan_14137580(tmp_path):
    """Как пишет сборка после T-16: в `overlay.json` печать `sostoyanie` (хеши плана, листа, привязки). Замер с верной печатью принимается (основание — хеш), с печатью другого входа — нет, даже если по времени «свежий»."""
    ctx, opus = _kazan_papka(tmp_path, zamer_svoj=True)
    SO = V._sostoyanie()
    S = SO.zagruzit(opus, list_ishodnyj=V._list_pokupatelya(ctx))
    ov_p = opus / 'overlay.json'
    ov = json.loads(ov_p.read_text(encoding='utf-8'))
    pe = SO.pechat(S.plan, S.list_put or V._list_pokupatelya(ctx), S.fit_lista if S.fit_lista is not None else S.fit)
    ov_p.write_text(json.dumps(dict(ov, **{SO.PECHAT: pe}), ensure_ascii=False), encoding='utf-8')
    os.utime(ov_p, ns=((1_780_000_000 + 60) * 10**9,) * 2)
    V.vhod_pervogo(ctx, {'plan': opus / 'plan-clean.json'}, opus)
    assert SO.zagruzit(opus, list_ishodnyj=V._list_pokupatelya(ctx)).zamer.osnovanie == 'hesh'
    ov_p.write_text(json.dumps(dict(ov, **{SO.PECHAT: dict(pe, plan='0' * 64)}), ensure_ascii=False), encoding='utf-8')
    os.utime(ov_p, ns=((1_780_000_000 + 60) * 10**9,) * 2)
    with pytest.raises(ValueError, match='замер от другого входа'):
        V.vhod_pervogo(ctx, {'plan': opus / 'plan-clean.json'}, opus)


# ── схема плана (вынесена из удалённого проверяльщика GPT, Z26 п.6) ──────────────────────────────────────────────────────

def _plan_skhema():
    return {'version': 1, 'name': 'p', 'units': 'm', 'meta': {'source': 'image'}, 'levels': [{
        'id': 'L0',
        'walls': [{'id': 'w1', 'from': [0, 0], 'to': [4, 0]}, {'id': 'w2', 'from': [4, 0], 'to': [4, 3]},
                  {'id': 'w3', 'from': [4, 3], 'to': [0, 3]}, {'id': 'w4', 'from': [0, 3], 'to': [0, 0]}, {'id': 'w5', 'from': [2, 0], 'to': [2, 3]}],
        'openings': [{'id': 'd1', 'wall': 'w5', 'type': 'door', 'offset': 1.0, 'width': 0.9}],
        'rooms': [{'id': 'r1', 'name': 'Кухня', 'polygon': [[0, 0], [2, 0], [2, 3], [0, 3]]},
                  {'id': 'r2', 'name': '2', 'polygon': [[2, 0], [4, 0], [4, 3], [2, 3]]}]}]}


def test_skhema_valid_and_broken_cases():
    ish = {'units': 'm', 'levels': [{'id': 'L0'}]}
    assert V.proverit_skhemu(_plan_skhema(), ish) == []
    assert V.skhema(_plan_skhema()) == []
    p = _plan_skhema(); p['levels'][0]['walls'].append({'id': 'w1', 'from': [0, 0], 'to': [1, 1]})
    assert any('повтор' in e for e in V.proverit_skhemu(p, ish))
    p = _plan_skhema(); p['levels'][0]['openings'][0]['wall'] = 'нет'
    assert any('стены' in e for e in V.proverit_skhemu(p, ish))
    p = _plan_skhema(); p['levels'][0]['rooms'][0]['polygon'] = [[0, 0], [1, 1]]
    assert any('polygon' in e for e in V.proverit_skhemu(p, ish))
    p = _plan_skhema(); p['levels'][0]['walls'][0]['from'] = [float('nan'), 0]
    assert any('from/to' in e for e in V.proverit_skhemu(p, ish))
    p = _plan_skhema(); p['units'] = 'cm'
    assert any('единицы' in e for e in V.proverit_skhemu(p, ish))
    p = _plan_skhema(); p['levels'][0]['id'] = 'L9'
    assert any('уровни' in e for e in V.proverit_skhemu(p, ish))
    p = _plan_skhema(); p['levels'][0]['openings'][0]['type'] = 'arch'
    assert any('тип' in e for e in V.proverit_skhemu(p, ish))
    assert V.proverit_skhemu([], ish) == ['план не словарь']
