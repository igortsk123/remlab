"""План-точка в КОНЕЧНОМ ответе /try (T-20261207-02; neftekamsk-14887290: 0,012 px/см — план 7×17 px уходил в result.json готовым).
`etazhi/podgonka.py` (tochka_v_rezultate, perepriviazat), `etazhi/rules/privyazka_tochka.json`, `try_etazhi.run_job`. Без сети и моделей (CI, job planner).
  • точка = И короткая длинная сторона, И малая доля ОБЛАСТИ ЧЕРТЕЖА; маленький верный план на большом листе с полями, подписями и соседями проходит (Astra 22);
  • точка → другая привязка (поиск формы `h` / вторая подгонка), нечем — отказ `no_plan`, result.json нет; замер — «не измерено»;
  • замена привязки ставит СОГЛАСОВАННЫЙ комплект (fit/fit-ruki, overlay.json, walls.csv, кадр) настоящим замерщиком — загрузчик, В3 и второй проход видят показанное положение;
    замер по новой не вышел — «не измерено» везде: ни числа, ни walls.csv прежнего положения, замена вторым проходом не решается (приёмка Astra 28);
  • −контроли: обычный план проходит как прежде; выключатель `vkl: false` — прежнее поведение (точка уходит в ответ)."""
import json
import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan'))
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan' / 'etazhi'))
sys.path.insert(0, str(ROOT / 'tests' / 'floorplan'))
import podgonka as PG  # noqa: E402
import sostoyanie as SO  # noqa: E402
import test_podgonka as TP  # noqa: E402
import test_try_etazhi as TE  # noqa: E402
import try_etazhi as te  # noqa: E402
import try_vtoroj_prohod as VT  # noqa: E402

R = PG.tochka_rules()
POINT = 0.012                                            # px/см живого дефекта


def result_of(s, x0=100.0, y0=80.0, h=None, imageWH=(1200, 900)):
    """result.json (см): одна комната 9 × 6,5 м на листе."""
    sheet = {'x0': x0, 'y0': y0, 'pxPerCm': s, **({'h': h} if h else {})}
    return {'source': {'imageW': imageWH[0], 'imageH': imageWH[1]},
            'panels': [{'id': 'p0', 'sheet': sheet, 'rooms': [{'contour': [[0, 0], [900, 0], [900, 650], [0, 650]]}], 'walls': [], 'openings': []}]}


def big_sheet(tmp_path):
    """лист 2400×2400: поля, строки подписей, соседние квартиры и маленький план 9 × 6,5 м при 0,15 px/см (135 × 98 px) посередине."""
    cv2 = pytest.importorskip('cv2')
    np = pytest.importorskip('numpy')
    rng = np.random.default_rng(1)
    img = np.clip(236 + rng.normal(0, 3, (2400, 2400, 1)), 0, 255).astype(np.uint8).repeat(3, axis=2)
    ink = (30, 30, 30)
    for y in (200, 260, 2150, 2210):
        cv2.putText(img, 'PLAN ETAZHA  KVARTIRA 65  M 1:100  PRIMECHANIYA', (200, y), cv2.FONT_HERSHEY_SIMPLEX, 1.4, ink, 3)
    for x, y in ((250, 500), (1850, 500), (250, 1700), (1850, 1700)):
        cv2.rectangle(img, (x, y), (x + 300, y + 220), ink, 4)
    for (x0, y0, x1, y1) in TP.GRID:
        cv2.rectangle(img, (int(1100 + x0 * 15), int(1150 + y0 * 15)), (int(1100 + x1 * 15), int(1150 + y1 * 15)), ink, 2)
    p = tmp_path / 'big.png'
    cv2.imwrite(str(p), cv2.GaussianBlur(img, (0, 0), 1.0))
    return p


# ── правило ───────────────────────────────────────────────────────────────────────────────────────────────────

def test_porogi_v_json_s_obyasneniem():
    assert R['vkl'] is True and R['min_dlinnaya_storona_px'] == 80 and R['min_dolya_oblasti'] == 0.02
    for k in ('_why', '_why_vkl', '_why_min_dlinnaya_storona_px', '_why_min_dolya_oblasti'):
        assert len(R[k]) > 40, k


def test_nuzhny_oba_priznaka():
    obl = (0.0, 0.0, 700.0, 900.0)
    assert PG.tochka((223.0, 795.0, 230.0, 812.0), obl, R)                      # живой случай: 7 × 17 px
    assert PG.tochka((0.0, 0.0, 135.0, 98.0), (0.0, 0.0, 5000.0, 5000.0), R) is None      # доля мала, но план читаемый
    assert PG.tochka((0.0, 0.0, 70.0, 60.0), (0.0, 0.0, 300.0, 250.0), R) is None         # сторона мала, но это заметная часть чертежа


def test_malenkij_vernyj_plan_na_bolshom_liste_prohodit(tmp_path):
    p = big_sheet(tmp_path)
    res = result_of(0.15, 1100.0, 1150.0, imageWH=(2400, 2400))
    r = PG.ramka_rezultata(res)
    assert PG._ploshchad(r) / (2400 * 2400) < 0.05                              # по доле всего листа (5 %) его бы отвергли
    assert PG.tochka_v_rezultate(res, p) is None
    assert PG.perepriviazat(res, TP.plan(), TP.fit_of(0.15, [1100.0, 1150.0]), p) is None
    assert res['panels'][0]['sheet'] == {'x0': 1100.0, 'y0': 1150.0, 'pxPerCm': 0.15}


def test_tochka_na_tom_zhe_bolshom_liste(tmp_path):
    v = PG.tochka_v_rezultate(result_of(POINT, 1100.0, 1150.0, imageWH=(2400, 2400)), big_sheet(tmp_path))
    assert v and v['plan_px'] == [10.8, 7.8] and 'план на листе' in v['prichina']


def test_bez_ramki_lista_i_bez_kartinki(tmp_path):
    res = result_of(POINT)
    assert PG.tochka_v_rezultate(res, tmp_path / 'net.png')                     # листа нет — область = весь лист из ответа
    del res['panels'][0]['sheet']
    assert PG.tochka_v_rezultate(res, tmp_path / 'net.png') is None


def test_poisk_formy_daet_ramku_vmesto_tochki(tmp_path):
    p = TP.sheet_png(tmp_path)
    res = result_of(POINT, h=[0.9, 0, 150.0, 0, 0.9, 100.0, 0, 0, 1])
    assert PG.tochka_v_rezultate(res, p) is None and PG.tochka_v_rezultate(res, p, po_h=False)
    assert PG.perepriviazat(res, TP.plan(), None, p) == 'поиск формы'
    sh = res['panels'][0]['sheet']
    assert (sh['x0'], sh['y0'], sh['pxPerCm']) == (150.0, 100.0, 0.9) and sh['h'][0] == 0.9
    assert PG.tochka_v_rezultate(res, p, po_h=False) is None


def test_nechem_perepriviazat_ramka_kak_byla(tmp_path):
    res = result_of(POINT)
    assert PG.perepriviazat(res, TP.plan(), TP.fit_of(POINT), tmp_path / 'net.png') is None
    assert res['panels'][0]['sheet']['pxPerCm'] == POINT


def test_zamer_ne_izmeren_ne_voskreshaetsya_iz_walls_csv(tmp_path):
    csv = tmp_path / 'walls.csv'
    csv.write_text('стена,длина_px,доля_на_чернилах,класс,между_гранями\nw1,10,1.0,на линии,\n', encoding='utf-8')
    ov = {'overlay_status': 'не легло', 'на_линии': None, 'ne_izmereno': 'привязка вырождена'}
    m = VT.mesto(ov, csv, po_granyam=True)
    assert m['na_linii'] is None and m['status'] == 'не легло' and 'na_linii_po_granyam' not in m
    with pytest.raises(ValueError):
        VT.mesto(ov, csv, strogo=True)


# ── конечный ответ задания ────────────────────────────────────────────────────────────────────────────────────

def chain_with_fit(tmp, fit, plan=None):
    ch = TE.fake_chain(tmp, plan=plan or TE.PLAN)
    inner = ch['agent']
    seen = {}

    def agent(ctx):
        rc = inner(ctx)
        (ctx.opus / 'overlay' / 'fit.json').write_text(json.dumps(fit), encoding='utf-8')
        (ctx.opus / 'overlay.json').write_text(json.dumps({'overlay_status': 'не легло', 'на_линии': 1.0, 'на_линии_по_граням': 1.0, 'покрыто': 0.013}), encoding='utf-8')
        from PIL import Image
        Image.new('RGB', (400, 374), (10, 10, 10)).save(ctx.opus / 'overlay' / 'overlay.png')
        seen['opus'] = ctx.opus
        return rc
    return dict(ch, agent=agent), seen


def run(tmp_path, sheet, monkeypatch, fit, plan=None):
    monkeypatch.setenv('TRIAL_ETAZHI_PY', sys.executable)
    a = TE.job_args(tmp_path, sheet)
    ch, seen = chain_with_fit(tmp_path, fit, plan)
    rc = te.run_job(a, ch)
    return rc, Path(a.workdir), seen['opus']


sheet = TE.sheet                                          # лист 400×300 с двумя линиями (фикстура)
BAD = {'shift_px': [200, 150], 'scale_px_per_unit_cm': POINT}


def test_itog_tochka_ne_otdayotsya_gotovoj(tmp_path, sheet, monkeypatch):
    from PIL import Image
    rc, wd, opus = run(tmp_path, sheet, monkeypatch, BAD)
    assert rc == 3 and not (wd / 'result.json').exists()
    err = json.loads((wd / 'error.json').read_text(encoding='utf-8'))
    assert err['code'] == 'no_plan' and err['retryable'] is False and 'план не распознан' in err['detail']
    ov = json.loads((opus / 'overlay.json').read_text(encoding='utf-8'))
    assert ov['на_линии'] is None and ov['на_линии_по_граням'] is None and ov['покрыто'] is None and 'не измерено' in ov['ne_izmereno']
    with Image.open(opus / 'overlay' / 'overlay.png') as im:
        assert im.getpixel((399, 70)) == (255, 255, 255) and im.getpixel((399, 100)) == (10, 10, 10)    # переписана только шапка


def test_itog_obychnyj_plan_kak_prezhde(tmp_path, sheet, monkeypatch):
    rc, wd, opus = run(tmp_path, sheet, monkeypatch, {'shift_px': [10, 20], 'scale_px_per_unit_cm': 0.5})
    assert rc == 0 and not (wd / 'error.json').exists()
    assert json.loads((wd / 'result.json').read_text(encoding='utf-8'))['panels'][0]['sheet'] == {'x0': 10, 'y0': 20, 'pxPerCm': 0.5}
    ov = json.loads((opus / 'overlay.json').read_text(encoding='utf-8'))
    assert ov['на_линии'] == 1.0 and 'ne_izmereno' not in ov


def test_vyklyuchatel_vozvrashchaet_prezhnee(tmp_path, sheet, monkeypatch):
    off = tmp_path / 'off.json'
    off.write_text(json.dumps(dict(R, vkl=False)), encoding='utf-8')
    monkeypatch.setattr(PG, 'TOCHKA_PATH', off)
    rc, wd, _opus = run(tmp_path, sheet, monkeypatch, BAD)
    assert rc == 0 and json.loads((wd / 'result.json').read_text(encoding='utf-8'))['panels'][0]['sheet']['pxPerCm'] == POINT


def test_itog_perepriviazan_vtoroj_podgonkoj(tmp_path, monkeypatch):
    p = TP.sheet_png(tmp_path, 'in.png')                  # настоящий чертёж плана при 0,9 px/см, подгонка стянута в точку
    rc, wd, _opus = run(tmp_path, p, monkeypatch, TP.fit_of(POINT, [600.0, 400.0], inl=1.0), plan=TP.plan())
    assert rc == 0, (wd / 'error.json').read_text(encoding='utf-8')
    res = json.loads((wd / 'result.json').read_text(encoding='utf-8'))
    sh = res['panels'][0]['sheet']
    assert sh['pxPerCm'] == pytest.approx(0.9, rel=0.05) and sh['x0'] == pytest.approx(150, abs=15) and sh['y0'] == pytest.approx(100, abs=15)
    assert PG.tochka_v_rezultate(res, p) is None and res['source']['preview']['crops'][0]['panel'] == 'p0'
    ov = json.loads((_opus / 'overlay.json').read_text(encoding='utf-8'))      # у снимка-заглушки замерщика нет — «не измерено», а не числа точки
    assert ov['на_линии'] is None and ov['overlay_status'] == 'не проверено' and not (_opus / 'overlay' / 'walls.csv').exists()


# ── согласованный комплект после замены привязки (ц. 2, приёмка Astra 28) ─────────────────────────────────────

def zadanie_s_tochkoj(tmp_path, monkeypatch, tablica=False):
    """Папка итога как после агента: настоящий чертёж плана (0,9 px/см), подгонка стянута в точку, замер `collect` — от точки («на линии» 1,0). Снимок — копии модулей из репо
    (`etazhi/steny/work`): перемер идёт настоящим `overlay_po_poisku`. `tablica` — есть таблица комнат, как на сайте: тогда привязку чинит уже `plan_po_rukam`. → (ctx, opus)."""
    pytest.importorskip('shapely')
    base = tmp_path / 'etazhi-copy'                                            # раскладка репо: overlay_po_poisku ищет ../../rules
    shutil.copytree(ROOT / 'tools' / 'floorplan' / 'etazhi', base, ignore=shutil.ignore_patterns('__pycache__'))
    snap = base / 'steny' / 'work'
    shutil.copy(base / 'plan_to_result.py', snap / 'plan_to_result.py')
    sheet = TP.sheet_png(tmp_path)
    ctx = te.Ctx(tmp_path, {'dir': str(snap), 'name': 'snap-test', 'sums_sha': 'a' * 64, 'date': '2026-12-07'}, 'JOB', sheet, '', None, 60.0, sys.executable)
    opus = ctx.opus
    (opus / 'overlay').mkdir(parents=True, exist_ok=True)
    (opus / 'answer.txt').write_text('ответ агента', encoding='utf-8')
    (opus / 'plan-clean.json').write_text(json.dumps(TP.plan(), ensure_ascii=False), encoding='utf-8')
    (opus / 'guard.json').write_text(json.dumps({'исход': 'готово'}, ensure_ascii=False), encoding='utf-8')
    (opus / 'overlay' / 'fit.json').write_text(json.dumps(TP.fit_of(POINT, [600.0, 400.0], inl=1.0)), encoding='utf-8')
    (opus / 'overlay.json').write_text(json.dumps({'overlay_status': 'не легло', 'на_линии': 1.0, 'на_линии_по_граням': 1.0, 'покрыто': 0.013}), encoding='utf-8')
    (opus / 'overlay' / 'walls.csv').write_text('стена,длина_px,доля_на_чернилах,класс\nw1,1,1.0,на линии\n', encoding='utf-8')
    pl = ctx.plans / ctx.sid
    pl.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(sheet, pl / 'plan.png')
    monkeypatch.setattr(te, 'podtyazhka_vkl', lambda *a, **k: (False, False))
    if tablica:
        (Path(ctx.wd) / 'komnaty.json').write_text(json.dumps(TP.tab(), ensure_ascii=False), encoding='utf-8')
    return ctx, opus


def sobrat(ctx):
    col = te.collect(ctx)
    return col, te.build_result(ctx, col, None)


def ne_zvat(*a, **k):
    raise AssertionError('второй проход позвал модель')


def vtoroj(ctx, col, res):
    out = VT.step(ctx, col, res, ne_zvat, zapusk_fn=ne_zvat, r=dict(VT.DEFAULTS, enabled=True), pre=[])
    return out['etazhi'][VT.RES_KEY]


def pokazano(res):
    sh = res['panels'][0]['sheet']
    return (sh['pxPerCm'], [sh['x0'], sh['y0']])


def polozhenie(fit):
    return (fit['scale_px_per_unit_cm'], list(fit['shift_px']))


@pytest.mark.parametrize('tablica', [False, True], ids=['zamena_v_konce', 'pochinena_pravkami'])
def test_skvoz_tochka_perepriviazka_zagruzchik_v3_vtoroj_prohod(tmp_path, monkeypatch, tablica):
    ctx, opus = zadanie_s_tochkoj(tmp_path, monkeypatch, tablica)
    col, res = sobrat(ctx)
    assert pokazano(res)[0] == pytest.approx(0.9, rel=0.05) and PG.tochka_v_rezultate(res, ctx.sheet) is None
    S = SO.zagruzit(opus, list_ishodnyj=VT._list_pokupatelya(ctx))                  # загрузчик: привязка = показанная, замер — свой, по хешу
    assert polozhenie(S.fit) == pokazano(res) and polozhenie(json.loads(Path(col['fit']).read_text(encoding='utf-8'))) == pokazano(res)
    assert S.zamer.izmereno and S.zamer.osnovanie == 'hesh' and not S.poisk_prinyat, S.zamer.prichina
    assert col['overlay'] == S.zamer.overlay and 'ne_izmereno' not in col['overlay'] and col['overlay']['overlay_status'] == 'легло' and col['overlay']['на_линии'] > 0.9
    assert len(S.zamer.steny) > 1, 'стены замера — новые, не строка точки'
    assert polozhenie(json.loads((opus / 'overlay' / 'fit.do-tochki.json').read_text(encoding='utf-8')))[0] == POINT      # прежняя привязка не потеряна
    m = VT.mera_v3(*VT.vhod_pervogo(ctx, col, opus), VT.KIND)                       # В3 первого плана — по загрузчику
    m2 = VT.mera_v3(col['plan'], VT._list_pokupatelya(ctx), col['fit'], col['overlay'], opus / 'overlay' / 'walls.csv', VT.KIND)   # и путём нового плана (замена)
    assert m['ocenka']['status'] == 'легло' and m['ocenka'] == m2['ocenka'] and m['klassy'] == m2['klassy']
    blk = vtoroj(ctx, col, res)                                                     # решение — по той же оценке
    if m['ocenka']['horoshij']:
        assert blk['itog'] == 'ne_nuzhen' and 'хороший по В3' in blk['pochemu']
    else:
        pytest.fail('синтетический чертёж по своему положению должен быть хорошим: %s' % m['ocenka'])


@pytest.mark.parametrize('tablica', [False, True], ids=['zamena_v_konce', 'pochinena_pravkami'])
def test_skvoz_zamer_po_novoj_ne_vyshel_ne_izmereno_vezde(tmp_path, monkeypatch, tablica):
    ctx, opus = zadanie_s_tochkoj(tmp_path, monkeypatch, tablica)
    monkeypatch.setattr(te, '_nalozhenie_poisk_telo', lambda *a, **k: 'замерщик упал')
    col, res = sobrat(ctx)
    assert pokazano(res)[0] == pytest.approx(0.9, rel=0.05)
    assert polozhenie(SO.fit_itoga(opus)[0]) == pokazano(res)                       # привязка итога — всё равно показанная
    ov = col['overlay']
    assert ov == json.loads((opus / 'overlay.json').read_text(encoding='utf-8')) and 'замерщик упал' in ov['ne_izmereno'] and ov['overlay_status'] == 'не проверено'
    assert ov['на_линии'] is None and ov['на_линии_по_граням'] is None and ov['покрыто'] is None
    assert not (opus / 'overlay' / 'walls.csv').exists() and (opus / 'overlay' / 'walls.do-tochki.csv').is_file() and (opus / 'overlay' / 'overlay.png').is_file()
    S = SO.zagruzit(opus, list_ishodnyj=VT._list_pokupatelya(ctx))
    assert not S.zamer.izmereno and S.zamer.overlay is None and S.zamer.steny is None
    with pytest.raises(ValueError, match='не посчитан для этого состояния'):
        VT.vhod_pervogo(ctx, col, opus)
    with pytest.raises(ValueError, match='не измерен'):
        VT.mera_v3(col['plan'], ctx.sheet, col['fit'], ov, opus / 'overlay' / 'walls.csv', VT.KIND)
    ok, pochemu, _pr, ocenka, _sha = VT._reshit_komplekta(VT.mera_v3, col, res, ctx.sheet, opus, {}, dict(VT.DEFAULTS), '')    # такой план новым — не заменяет
    assert ok is False and ocenka is None and 'не посчиталась' in pochemu
    blk = vtoroj(ctx, col, res)                                                     # и нынешним — не судится: модель не зовётся
    assert blk['itog'] == 'ostavlen' and 'не посчиталась' in blk['pochemu']


def test_pometka_ne_izmereno_sama_po_sebe_zakryvaet_zagruzchik(tmp_path):
    """даже если walls.csv и остальные файлы на месте и свежие — метка в overlay.json решает."""
    opus = tmp_path / 'opus'
    (opus / 'overlay').mkdir(parents=True)
    (opus / 'plan-clean.json').write_text(json.dumps(TP.plan()), encoding='utf-8')
    (opus / 'overlay' / 'fit.json').write_text(json.dumps(TP.fit_of()), encoding='utf-8')
    (opus / 'overlay' / 'walls.csv').write_text('стена,длина_px,класс\nw1,10,на линии\n', encoding='utf-8')
    (opus / 'overlay.json').write_text(json.dumps({'overlay_status': 'легло', 'на_линии': 1.0}), encoding='utf-8')
    assert SO.zagruzit(opus).zamer.izmereno                                          # −контроль: без метки это свой замер
    (opus / 'overlay.json').write_text(json.dumps({'overlay_status': 'не легло', 'ne_izmereno': 'привязка вырождена'}), encoding='utf-8')
    Z = SO.zagruzit(opus).zamer
    assert not Z.izmereno and Z.prichina == 'привязка вырождена'


def test_ramka_po_poisku_formy_zamer_ne_izmeren(tmp_path, monkeypatch):
    ctx, opus = zadanie_s_tochkoj(tmp_path, monkeypatch)
    res = result_of(POINT, h=[0.9, 0, 150.0, 0, 0.9, 100.0, 0, 0, 1])
    col = te.collect(ctx)
    te.privyazka_ne_tochka(ctx, col, res, col['fit'])
    assert res['panels'][0]['sheet']['pxPerCm'] == 0.9
    assert col['overlay']['на_линии'] is None and col['overlay']['overlay_status'] == 'не проверено' and 'поиску формы' in col['overlay']['ne_izmereno']
    assert not (opus / 'overlay' / 'walls.csv').exists() and not SO.zagruzit(opus).zamer.izmereno


def test_zhurnal_pravok_posle_zameny_privyazki_shoditsya(tmp_path, monkeypatch):
    """правки человека с множителем k: после замены привязки fit.json и fit-ruki.json в обычной связи fit / k — сверка журнала (`fit_posle_pravok`) проходит."""
    ctx, opus = zadanie_s_tochkoj(tmp_path, monkeypatch)
    monkeypatch.setattr(te, 'nalozhenie_itoga', lambda *a, **k: 'без замера')
    col = te.collect(ctx)
    ruki = {'zh': {'k': 1.25, 'fit_baza': {'iz': {}, 'baza': {}}}, 'fit': opus / 'overlay' / 'fit-ruki.json', 'do': None}
    te.privyazka_v_komplekt(ctx, col, ruki, TP.fit_of(0.72, [150.0, 100.0]))
    zhurnal = Path(ctx.wd) / 'ruki.json'
    assert 'fit_baza' not in json.loads(zhurnal.read_text(encoding='utf-8'))
    fp = SO.fit_posle_pravok(col['fit'], None, zhurnal)
    assert fp == opus / 'overlay' / 'fit-ruki.json' and polozhenie(json.loads(fp.read_text(encoding='utf-8'))) == (0.72, [150.0, 100.0])
    assert json.loads(Path(col['fit']).read_text(encoding='utf-8'))['scale_px_per_unit_cm'] == pytest.approx(0.9)


@pytest.mark.parametrize('tablica', [False, True], ids=['zamena_v_konce', 'pochinena_pravkami'])
def test_sboj_posredi_zameny_ne_ostavlyaet_chisel_tochki(tmp_path, monkeypatch, tablica):
    ctx, opus = zadanie_s_tochkoj(tmp_path, monkeypatch, tablica)
    def upal(*a, **k):
        raise OSError('диск')
    monkeypatch.setattr(VT, '_sostoyanie', upal)
    col = te.collect(ctx)
    res = te.build_result(ctx, col, None)
    assert PG.tochka_v_rezultate(res, ctx.sheet) is None
    ov = col['overlay']
    assert ov['на_линии'] is None and 'ne_izmereno' in ov and not (opus / 'overlay' / 'walls.csv').exists()
    assert not SO.zagruzit(opus).zamer.izmereno
