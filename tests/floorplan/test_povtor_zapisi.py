"""Повтор записи на стенде (Z101, директор 22.12 ❓11 (А)): ответы сотни v17 по sha256 листа, денег 0, нейросеть не зовётся.

Включается только `TRIAL_POVTOR_ZAPISI`; без неё /try идёт как сейчас (тесты «выкл» ниже + весь test_try_etazhi/test_worker без переменной).
Нет записи — честный отказ «нет записанного ответа». Ответ кладётся байт в байт; снимок не меняется (агенту — заглушка claude и счётчика)."""
import importlib
import importlib.util
import io
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan'))
sys.path.insert(1, str(ROOT / 'tools' / 'ops'))
import povtor_zapisi as PZ  # noqa: E402
import try_etazhi as te  # noqa: E402
import worker as wk  # noqa: E402

_spec = importlib.util.spec_from_file_location('t_try_etazhi_dlya_povtora', Path(__file__).resolve().parent / 'test_try_etazhi.py')
T = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(T)

JOB_V17 = 'x1GowGAo21fNCraLA2zS6w'
OTVET = 'ответ агента v17 — {"levels": []}\r\n  с хвостом и пробелами  \n'.encode('utf-8')   # байты как есть: \r, пробелы, кириллица


def v17(tmp, list_bytes, job=JOB_V17, opus=OTVET, bez=(), razbor=False, popytki=1, raznye=False, vhod='input.jpg', sheet=None):
    """Папки сотни v17: itog.jsonl + trial/<job>/a1-*/ как у живой (input.jpg, vlm2, vlm6, vetka-a/raw/opus)."""
    sid = PZ._sid(job)
    trial = tmp / 'trial'
    for n in range(popytki):
        a1 = trial / job / f'a1-12154{n}'
        run = a1 / 'etazhi' / 'run'
        f = {run / 'vlm2' / sid / 'labels5.json': json.dumps(T.L5, ensure_ascii=False).encode(),
             run / 'vlm2' / sid / 'raw-T-labels5.txt': b'raw labels5',
             run / 'vlm2' / sid / 'calls.jsonl': b'{"usd": 0.0046}\n',
             run / 'vlm6' / sid / 'labels6-try.json': json.dumps(T.L5, ensure_ascii=False).encode(),
             run / 'vlm6' / sid / 'trace-try.jsonl': b'{"promptText": "x"}\n',
             run / 'vetka-a' / 'raw' / 'opus' / f'{sid}__b.txt': opus + (str(n).encode() if raznye else b''),
             a1 / vhod: list_bytes}
        if razbor:
            f[a1 / 'komnaty-razbor.json'] = b'{"otvet": {}}'
        if sheet is not None:
            f[a1 / PZ.LIST] = sheet                                   # лист попытки после prepare — вход сборки «рамкой»
        for p, b in f.items():
            if p.name in bez:
                continue
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(b)
    itog = tmp / 'itog.jsonl'
    itog.write_text(json.dumps({'id': 'z47-002', 'file': '044ee918.jpeg', 'job': job, 'outcome': 'done'}) + '\n', encoding='utf-8')
    return itog, trial


def _list(tmp):
    from PIL import Image
    p = tmp / 'in.png'
    im = Image.new('RGB', (400, 300), 'white')
    for x in range(40, 360):
        for y in (60, 240):
            im.putpixel((x, y), (0, 0, 0))
    im.save(p)
    return p


@pytest.fixture
def zapisi(tmp_path, monkeypatch):
    """Записи собраны из «v17» по тому же листу, что пойдёт в задание; режим повтора включён."""
    lst = _list(tmp_path)
    itog, trial = v17(tmp_path, lst.read_bytes())
    out = tmp_path / 'zapisi'
    sch = PZ.sobrat(itog, trial, out)
    assert sch['zapisano'] == 1 and sch['propusk'] == []
    monkeypatch.setenv(PZ.PEREM, str(out))
    return out, lst


CHITATELI = ('reader_v2.py', te.LABELS6, te.RUNNER, 'claude', 'uchetki_claude.py', 'uchetki_limit.py')


def bez_seti(monkeypatch):
    """Вызов читателя, раннера агента, claude или счётчика учёток процессом — провал теста; прочее (код листа, заглушки снимка) — как есть."""
    for imya in ('run', 'Popen'):
        nastoyashchij = getattr(subprocess, imya)

        def strazh(cmd, *a, _n=nastoyashchij, **k):
            if any(Path(str(x)).name in CHITATELI for x in (cmd if isinstance(cmd, (list, tuple)) else [cmd])):
                raise AssertionError(f'повтор записи позвал программу: {cmd}')
            return _n(cmd, *a, **k)
        monkeypatch.setattr(te.subprocess, imya, strazh)


# ── сборка записей ──────────────────────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize('vhod', ['input.jpg', 'input.png'])   # воркер кладёт лист с расширением по типу (v17: 5 листов — input.png)
def test_sobrat_bajt_v_bajt_i_istochnik(tmp_path, vhod):
    lst = _list(tmp_path)
    itog, trial = v17(tmp_path, lst.read_bytes(), razbor=True, vhod=vhod)
    out = tmp_path / 'zapisi'
    assert PZ.sobrat(itog, trial, out)['zapisano'] == 1
    d = out / PZ.sha_file(lst)
    ist = json.loads((d / 'ISTOCHNIK.json').read_text(encoding='utf-8'))
    assert ist['job'] == JOB_V17 and ist['id'] == 'z47-002' and ist['sha256_lista'] == PZ.sha_file(lst)
    assert (d / 'opus__b.txt').read_bytes() == OTVET and 'calls.jsonl' not in os.listdir(d)       # деньги v17 не переносим
    assert sorted(ist['sha256']) == sorted(f for f in os.listdir(d) if f != 'ISTOCHNIK.json')
    again = PZ.sobrat(itog, trial, out)
    assert again['zapisano'] == 0 and again['uzhe'] == 1                                          # повтор сборки — ничего не переписывает


@pytest.mark.parametrize('kw,slova', [
    (dict(bez=('labels6-try.json',)), 'нет попытки с полной записью'),
    (dict(bez=('try-x1GowGAo21fNCraL__b.txt',)), 'нет попытки с полной записью'),
    (dict(popytki=2, raznye=True), 'с разными ответами'),
])
def test_sobrat_nepolnoe_ne_beryot(tmp_path, kw, slova):
    lst = _list(tmp_path)
    itog, trial = v17(tmp_path, lst.read_bytes(), **kw)
    sch = PZ.sobrat(itog, trial, tmp_path / 'zapisi')
    assert sch['zapisano'] == 0 and slova in sch['propusk'][0]


# ── раскладка в задание ─────────────────────────────────────────────────────────────────────────────────────────
def test_polozhit_bajt_v_bajt(zapisi, tmp_path):
    out, lst = zapisi
    wd = tmp_path / 'wd'
    r = PZ.polozhit(lst, wd, 'try-NovyjNomerLista')
    raw = wd / 'etazhi' / 'run' / 'vetka-a' / 'raw' / 'opus' / 'try-NovyjNomerLista__b.txt'
    assert raw.read_bytes() == OTVET                                                              # байт в байт, под номером нового задания
    assert (wd / 'etazhi' / 'run' / 'vlm2' / 'try-NovyjNomerLista' / 'labels5.json').is_file()
    assert (wd / 'etazhi' / 'run' / 'vlm6' / 'try-NovyjNomerLista' / 'labels6-try.json').is_file()
    assert not (wd / 'etazhi' / 'run' / 'vlm2' / 'try-NovyjNomerLista' / 'calls.jsonl').exists()  # денег нет
    assert r['istochnik']['job'] == JOB_V17 and len(r['polozheno']) == 5
    assert PZ.polozhit(lst, wd, 'try-NovyjNomerLista')['polozheno'] == []                        # фаза «строим» в той же папке — не переписывает


def test_net_zapisi_chestnyj_otkaz(zapisi, tmp_path):
    drugoj = tmp_path / 'drugoj.png'
    drugoj.write_bytes(zapisi[1].read_bytes() + b'\0')                                            # другой байт — другой лист
    with pytest.raises(PZ.NetZapisi, match='нет записанного ответа'):
        PZ.polozhit(drugoj, tmp_path / 'wd', 'try-x')
    assert not (tmp_path / 'wd').exists()


@pytest.mark.parametrize('fajl', PZ.NUZHNY)
def test_nepolnaya_zapis_otkaz(zapisi, tmp_path, fajl):
    out, lst = zapisi
    (out / PZ.sha_file(lst) / fajl).unlink()                                                      # без любого из трёх лист читался бы платно
    with pytest.raises(PZ.NetZapisi, match=f'нет записанного ответа.*{fajl}'):
        PZ.polozhit(lst, tmp_path / 'wd', 'try-x')
    assert not (tmp_path / 'wd').exists()


def test_isporchennaya_zapis_ne_beryot(zapisi, tmp_path):
    out, lst = zapisi
    (out / PZ.sha_file(lst) / 'opus__b.txt').write_bytes(OTVET + b' ')
    with pytest.raises(PZ.NetZapisi, match='байт в байт'):
        PZ.polozhit(lst, tmp_path / 'wd', 'try-x')
    assert not (tmp_path / 'wd' / 'etazhi').exists()                                              # сверка — до первой записи в задание


def test_chuzhoj_fajl_v_zadanii_ne_perepisyvaet(zapisi, tmp_path):
    _out, lst = zapisi
    raw = tmp_path / 'wd' / 'etazhi' / 'run' / 'vetka-a' / 'raw' / 'opus' / 'try-x__b.txt'
    raw.parent.mkdir(parents=True)
    raw.write_bytes('чужой ответ'.encode())
    with pytest.raises(PZ.NetZapisi, match='не кладу поверх'):
        PZ.polozhit(lst, tmp_path / 'wd', 'try-x')
    assert raw.read_bytes() == 'чужой ответ'.encode()


def test_zhurnal_s_dopisannymi_strokami_ne_otkaz(zapisi, tmp_path):
    """trace-try.jsonl: задание дописывает свои строки после записанных — копия папки (сборка «рамкой») не отказ; файл не переписан."""
    _out, lst = zapisi
    wd = tmp_path / 'wd'
    PZ.polozhit(lst, wd, 'try-x')
    tr = wd / 'etazhi' / 'run' / 'vlm6' / 'try-x' / 'trace-try.jsonl'
    s_hvostom = tr.read_bytes() + b'{"stepName": "try_effort_reshenie"}\n'
    tr.write_bytes(s_hvostom)
    assert PZ.polozhit(lst, wd, 'try-x')['polozheno'] == []
    assert tr.read_bytes() == s_hvostom


@pytest.mark.parametrize('chuzhoe', [b'{"chuzhaya": 1}\n', b''])     # другое начало или короче записи — отказ
def test_zhurnal_s_chuzhim_nachalom_otkaz(zapisi, tmp_path, chuzhoe):
    _out, lst = zapisi
    tr = tmp_path / 'wd' / 'etazhi' / 'run' / 'vlm6' / 'try-x' / 'trace-try.jsonl'
    tr.parent.mkdir(parents=True)
    tr.write_bytes(chuzhoe)
    with pytest.raises(PZ.NetZapisi, match='не кладу поверх'):
        PZ.polozhit(lst, tmp_path / 'wd', 'try-x')
    assert tr.read_bytes() == chuzhoe


def test_pustoj_zhurnal_zapisi_ne_prinimaet_lyuboj(zapisi, tmp_path):
    """Приёмка r4 З1: в записи trace-try.jsonl пустой — «начинается с записи» пусто, любой журнал задания не годится: отказ; пустой у задания — равный, проходит."""
    out, lst = zapisi
    d = next(p for p in out.iterdir() if p.is_dir())
    (d / 'trace-try.jsonl').write_bytes(b'')
    ist = json.loads((d / 'ISTOCHNIK.json').read_text(encoding='utf-8'))
    ist['sha256']['trace-try.jsonl'] = PZ.sha_file(d / 'trace-try.jsonl')
    (d / 'ISTOCHNIK.json').write_text(json.dumps(ist, ensure_ascii=False), encoding='utf-8')
    tr = tmp_path / 'wd' / 'etazhi' / 'run' / 'vlm6' / 'try-x' / 'trace-try.jsonl'
    tr.parent.mkdir(parents=True)
    tr.write_bytes(b'{"lyuboj": 1}\n')
    with pytest.raises(PZ.NetZapisi, match='не кладу поверх'):
        PZ.polozhit(lst, tmp_path / 'wd', 'try-x')
    assert tr.read_bytes() == b'{"lyuboj": 1}\n'
    tr.write_bytes(b'')
    assert 'trace-try.jsonl' not in PZ.polozhit(lst, tmp_path / 'wd', 'try-x')['polozheno']


def test_dopisyvat_mozhno_tolko_zhurnal(zapisi, tmp_path):
    """Ответ с лишним хвостом — не журнал: отказ, как раньше (ответ берётся только байт в байт)."""
    _out, lst = zapisi
    wd = tmp_path / 'wd'
    PZ.polozhit(lst, wd, 'try-x')
    raw = wd / 'etazhi' / 'run' / 'vetka-a' / 'raw' / 'opus' / 'try-x__b.txt'
    raw.write_bytes(raw.read_bytes() + b'hvost')
    with pytest.raises(PZ.NetZapisi, match='не кладу поверх'):
        PZ.polozhit(lst, wd, 'try-x')
    assert PZ.DOPISYVAEMYE == ('trace-try.jsonl',)


# ── задание целиком: запись → без вызовов, нет записи → отказ ────────────────────────────────────────────────────
def test_zadanie_po_zapisi_bez_vyzovov(zapisi, tmp_path, monkeypatch):
    monkeypatch.setenv('TRIAL_ETAZHI_PY', sys.executable)
    _out, lst = zapisi
    a = T.job_args(tmp_path, lst)
    ch = T.fake_chain(tmp_path)
    vidno = {}

    def agent(ctx):                                                   # агент снимка увидел бы готовый ответ и не позвал бы нейросеть
        raw = ctx.run / 'vetka-a' / 'raw' / 'opus' / f'{ctx.sid}__b.txt'
        vidno['raw'] = raw.read_bytes()
        vidno['env'] = PZ.env_agenta()                               # то, что agent_step добавляет к окружению раннера (связь — test_agent_step_peredayot_env_povtora)
        return T.fake_chain(tmp_path / 'f2')['agent'](ctx)
    (tmp_path / 'f2').mkdir()
    ch.update(labels5=te.labels5_step, labels6=te._komnaty_labels6, agent=agent)   # настоящие шаги подписей: лежащий ответ, без вызова
    bez_seti(monkeypatch)
    assert te.run_job(a, ch) == 0
    assert vidno['env']['OPUS_AGENT_CLAUDE'] == vidno['env']['OPUS_AGENT_LIMIT_CMD'] == PZ.ZAGLUSHKA
    assert vidno['raw'] == OTVET
    res = json.loads((Path(a.workdir) / 'result.json').read_text(encoding='utf-8'))
    assert res['costUsd'] == 0.0 and res['etazhi']['verdict'] == 'ready'


def test_zadanie_bez_zapisi_otkaz_bez_vyzovov(zapisi, tmp_path, monkeypatch):
    monkeypatch.setenv('TRIAL_ETAZHI_PY', sys.executable)
    drugoj = tmp_path / 'drugoj.png'
    drugoj.write_bytes(zapisi[1].read_bytes() + b'\0')
    a = T.job_args(tmp_path, drugoj)
    zvali = []
    ch = T.fake_chain(tmp_path, calls=zvali)
    assert te.run_job(a, ch) == 3
    err = json.loads((Path(a.workdir) / 'error.json').read_text(encoding='utf-8'))
    assert err['code'] == 'pipeline_error' and err['retryable'] is False and 'нет записанного ответа' in err['detail']
    assert zvali == []                                                # ни подписей, ни агента


# ── второй ключ: лист сборки «Поправить рамкой» (sheet.png задания, не загрузка; директор 23.12) ───────────────────────
@pytest.fixture
def zapisi_s_listom(tmp_path, monkeypatch):
    """Запись, где загрузка (input.jpg) и лист после prepare (sheet.png) — разные байты, как у живого задания v17."""
    lst = _list(tmp_path)
    itog, trial = v17(tmp_path, b'JPEG-zagruzka ' + lst.read_bytes(), sheet=lst.read_bytes())
    out = tmp_path / 'zapisi'
    assert PZ.sobrat(itog, trial, out)['zapisano'] == 1
    monkeypatch.setenv(PZ.PEREM, str(out))
    vhod = tmp_path / 'ramka' / 'dorabotka-vhod.png'                 # как `dorabotka_worker.sborka_v_processe`: копия sheet.png задания
    vhod.parent.mkdir()
    vhod.write_bytes(lst.read_bytes())
    return out, vhod


def test_sobrat_pishet_klyuch_lista_i_dopisyvaet_staroe(tmp_path):
    lst = _list(tmp_path)
    itog, trial = v17(tmp_path, b'JPEG-zagruzka ' + lst.read_bytes(), sheet=lst.read_bytes())
    out = tmp_path / 'zapisi'
    PZ.sobrat(itog, trial, out)
    d = next(out.iterdir())
    p = d / 'ISTOCHNIK.json'
    ist = json.loads(p.read_text(encoding='utf-8'))
    assert ist['sha256_sheet'] == PZ.sha_file(lst) != ist['sha256_lista']
    del ist['sha256_sheet']                                          # запись, собранная до второго ключа
    p.write_text(json.dumps(ist, ensure_ascii=False), encoding='utf-8')
    do = {f.name: f.read_bytes() for f in d.iterdir() if f.name != 'ISTOCHNIK.json'}
    sch = PZ.sobrat(itog, trial, out)
    assert (sch['zapisano'], sch['dopolneno'], sch['uzhe']) == (0, 1, 0)
    novoe = json.loads(p.read_text(encoding='utf-8'))
    assert novoe == {**ist, 'sha256_sheet': PZ.sha_file(lst)}       # дописан только второй ключ
    assert {f.name: f.read_bytes() for f in d.iterdir() if f.name != 'ISTOCHNIK.json'} == do   # ответы не тронуты
    assert PZ.sobrat(itog, trial, out)['uzhe'] == 1


def test_sobrat_ne_perepisyvaet_drugoj_klyuch_lista(tmp_path):
    """Приёмка r4 З2: в записи уже ДРУГОЙ sha256_sheet при тех же ответах — не заменяю молча: запись как была, строка «ключ листа расходится»."""
    lst = _list(tmp_path)
    itog, trial = v17(tmp_path, b'JPEG-zagruzka ' + lst.read_bytes(), sheet=lst.read_bytes())
    out = tmp_path / 'zapisi'
    PZ.sobrat(itog, trial, out)
    p = next(out.iterdir()) / 'ISTOCHNIK.json'
    ist = json.loads(p.read_text(encoding='utf-8'))
    ist['sha256_sheet'] = 'f' * 64
    p.write_text(json.dumps(ist, ensure_ascii=False), encoding='utf-8')
    bylo = p.read_bytes()
    sch = PZ.sobrat(itog, trial, out)
    assert (sch['zapisano'], sch['dopolneno'], sch['uzhe']) == (0, 0, 0)
    assert len(sch['propusk']) == 1 and 'ключ листа расходится' in sch['propusk'][0]
    assert p.read_bytes() == bylo


def test_ramka_v_povtore_nahodit_zapis_po_listu(zapisi_s_listom, tmp_path):
    _out, vhod = zapisi_s_listom
    r = PZ.polozhit(vhod, tmp_path / 'wd', 'try-NovyjNomerLista')
    assert r['istochnik']['job'] == JOB_V17 and len(r['polozheno']) == 5
    raw = tmp_path / 'wd' / 'etazhi' / 'run' / 'vetka-a' / 'raw' / 'opus' / 'try-NovyjNomerLista__b.txt'
    assert raw.read_bytes() == OTVET


def test_ramka_v_povtore_sobiraetsya(zapisi_s_listom, tmp_path, monkeypatch):
    """Сборка «рамкой» в режиме повтора: вход — копия sheet.png, ответ агента подменён (как у `sborka_v_processe`: агент не зовётся), подписи — записанные."""
    monkeypatch.setenv('TRIAL_ETAZHI_PY', sys.executable)
    _out, vhod = zapisi_s_listom
    a = T.job_args(tmp_path, vhod)
    ch = T.fake_chain(tmp_path)
    ch.update(labels5=te.labels5_step, labels6=te._komnaty_labels6)
    bez_seti(monkeypatch)
    assert te.run_job(a, ch) == 0
    res = json.loads((Path(a.workdir) / 'result.json').read_text(encoding='utf-8'))
    assert res['costUsd'] == 0.0 and res['etazhi']['verdict'] == 'ready'


def test_ramka_dve_zapisi_s_odnim_listom_otkaz(zapisi_s_listom, tmp_path):
    out, vhod = zapisi_s_listom
    d = next(p for p in out.iterdir() if p.is_dir())
    vtoraya = out / ('f' * 64)
    vtoraya.mkdir()
    for f in d.iterdir():
        (vtoraya / f.name).write_bytes(f.read_bytes())
    with pytest.raises(PZ.NetZapisi, match='записей с этим листом 2'):
        PZ.polozhit(vhod, tmp_path / 'wd', 'try-x')
    assert not (tmp_path / 'wd').exists()


def test_ramka_chuzhoj_list_otkaz(zapisi_s_listom, tmp_path):
    drugoj = tmp_path / 'drugoj.png'
    drugoj.write_bytes(zapisi_s_listom[1].read_bytes() + b'\0')
    with pytest.raises(PZ.NetZapisi, match='нет записанного ответа'):
        PZ.polozhit(drugoj, tmp_path / 'wd', 'try-x')


def test_ramka_bez_povtora_zapisi_ne_trogaet(tmp_path, monkeypatch):
    """Боевой путь (переменной повтора нет): сборка «рамкой» из sheet.png идёт как раньше — записи не ищутся вовсе."""
    monkeypatch.delenv(PZ.PEREM, raising=False)
    monkeypatch.setenv('TRIAL_ETAZHI_PY', sys.executable)

    def nelzya(*_a, **_k):
        raise AssertionError('без режима повтора записи искать нельзя')
    for imya in ('zapis', 'polozhit', '_po_listu'):
        monkeypatch.setattr(PZ, imya, nelzya)
    a = T.job_args(tmp_path, _list(tmp_path))
    assert te.run_job(a, T.fake_chain(tmp_path)) == 0
    assert json.loads((Path(a.workdir) / 'result.json').read_text(encoding='utf-8'))['etazhi']['verdict'] == 'ready'


def test_shagi_chteniya_ne_zovut_v_povtore(zapisi, tmp_path, monkeypatch):
    """Страховка: если файла записи в задании нет — шаги подписей не зовут читателя (и Sonnet по подписке тоже)."""
    bez_seti(monkeypatch)
    ctx = te.Ctx(tmp_path / 'wd', {'dir': str(tmp_path)}, 'AbCdEfGhIjKlMnOp', zapisi[1], '', lambda _s: None, 10.0, sys.executable, slot=False)
    ctx.run.mkdir(parents=True)
    assert te.labels5_step(ctx) is None and te._komnaty_labels6(ctx) is None


class _Zapusk(Exception):
    pass


def test_agent_step_kladyot_otvet_posle_perenosa(zapisi, tmp_path, monkeypatch):
    """Живой прогон 22.12 нашёл: перед агентом `nezakonchennyj_v_storonu` уносит `run/` (ответа ещё нет) — с ним и положенный ответ; раннер звал агента.
    Теперь к запуску раннера ответ снова лежит байт в байт, а окружение — с заглушкой."""
    import try_effort
    _out, lst = zapisi
    ctx = te.Ctx(tmp_path / 'wd', {'dir': str(tmp_path)}, 'AbCdEfGhIjKlMnOp', tmp_path / 'sheet.png', '', lambda _s: None, 10.0, sys.executable, slot=False)
    ctx.povtor_vhod = lst
    te.povtor_polozhit(ctx)
    raw = ctx.run / 'vetka-a' / 'raw' / 'opus' / f'{ctx.sid}__b.txt'
    monkeypatch.setattr(try_effort, 'resolve', lambda c: {'effort': 'high'})
    monkeypatch.setattr(te, 'gemini_dlya_opus', lambda c: None)
    monkeypatch.setattr(te, 'flag_ocr_zaranee', lambda c: None)
    pri_zapuske = {}

    def popen(cmd, env=None, **k):
        pri_zapuske.update(raw=raw.read_bytes() if raw.exists() else None, env=env)
        raise _Zapusk
    monkeypatch.setattr(te.subprocess, 'Popen', popen)
    with pytest.raises(_Zapusk):
        te.agent_step(ctx)
    assert (ctx.root / te.RUN_BROSHENO).is_dir()                      # перенос был
    assert pri_zapuske['raw'] == OTVET and pri_zapuske['env']['OPUS_AGENT_CLAUDE'] == PZ.ZAGLUSHKA


def test_agent_step_bez_lista_otkaz(zapisi, tmp_path, monkeypatch):
    ctx = te.Ctx(tmp_path / 'wd', {'dir': str(tmp_path)}, 'AbCdEfGhIjKlMnOp', tmp_path / 'sheet.png', '', lambda _s: None, 10.0, sys.executable, slot=False)
    monkeypatch.setattr(te.subprocess, 'Popen', lambda *a, **k: pytest.fail('раннер запущен без записи'))
    with pytest.raises(te.EtazhiError, match='нет записанного ответа'):
        te.agent_step(ctx)


def test_razbor_slov_v_povtore_otkaz(zapisi, tmp_path, monkeypatch):
    import komnaty_tablica as KT
    monkeypatch.setattr(KT, 'nuzhen_razbor', lambda slova, l6: True)
    monkeypatch.setattr(KT, 'razbor', lambda *a, **k: pytest.fail('модель разбора позвана в повторе'))
    monkeypatch.setattr(te, 'slova_cheloveka', lambda ctx: 'три комнаты, кухня 12')
    ctx = te.Ctx(tmp_path / 'wd', {'dir': str(tmp_path)}, 'AbCdEfGhIjKlMnOp', zapisi[1], '', lambda _s: None, 10.0, sys.executable, slot=False)
    (tmp_path / 'wd').mkdir()
    with pytest.raises(te.EtazhiError, match='нет записанного ответа'):
        te._komnaty_razbor(ctx, {'rooms': []})


def test_vorota_limita_bez_uchetok(zapisi, monkeypatch):
    import uchetki
    monkeypatch.setattr(uchetki, 'best_numbers', lambda: pytest.fail('учётки опрошены в повторе'))
    monkeypatch.setenv('OPUS_AGENT_LIMIT_CMD', '/net/takogo')
    assert te.limit_numbers() == (0, 0, 0, 0)


# ── заглушка для снимка: контракт opus_agent ────────────────────────────────────────────────────────────────────
def test_zaglushka_ispolnyaemaya_i_otvechaet():
    assert os.access(PZ.ZAGLUSHKA, os.X_OK)                           # снимок зовёт её как программу: бит исполнения в git (100755)
    v = subprocess.run([PZ.ZAGLUSHKA, '--version'], capture_output=True, text=True, timeout=30)
    assert v.returncode == 0 and 'povtor-zapisi' in v.stdout
    c = subprocess.run([PZ.ZAGLUSHKA, '--chisla'], capture_output=True, text=True, timeout=30)
    assert c.stdout.split() == ['0', '0', '0', '0']


def _vyzov(tekst):
    msg = json.dumps({'type': 'user', 'message': {'role': 'user', 'content': [{'type': 'text', 'text': tekst}]}}) + '\n'
    out = io.StringIO()
    old = sys.stdout
    sys.stdout = out
    try:
        rc = PZ.zaglushka(['-p', '--input-format', 'stream-json'], io.StringIO(msg))
    finally:
        sys.stdout = old
    return rc, [json.loads(x) for x in out.getvalue().splitlines()]


def test_zaglushka_list_otkaz_kontrol_ok():
    rc, ev = _vyzov(PZ.KONTROL)
    assert rc == 0 and ev[0]['apiKeySource'] == 'none' and ev[-1]['result'] == 'OK' and not ev[-1]['is_error']
    rc, ev = _vyzov('Прочитай план квартиры на картинке')
    assert rc == 1 and ev[-1]['is_error'] and 'нет записанного ответа' in ev[-1]['result']


def test_preflight_snimka_prohodit_na_zaglushke(tmp_path, monkeypatch):
    """Контракт с `opus_agent.preflight` (та же версия, что в снимке): контрольный вызов, подписка (apiKeySource none), накладные токены, счётчик."""
    for k, v in PZ.env_agenta({PZ.PEREM: str(tmp_path)}).items():
        monkeypatch.setenv(k, v)
    monkeypatch.setenv('OPUS_AGENT_CWD', str(tmp_path / 'cwd'))
    import opus_agent
    oa = importlib.reload(opus_agent)
    try:
        info = oa.preflight(str(tmp_path / 'out'))
        assert info['вход'] == 'подписка' and info['версия'].startswith('povtor-zapisi') and info['накладные входные токены'] == 1
    finally:
        monkeypatch.undo()
        importlib.reload(opus_agent)


# ── без переменной — как сейчас ─────────────────────────────────────────────────────────────────────────────────
def test_vykl_nichego_ne_menyaet(tmp_path, monkeypatch):
    monkeypatch.delenv(PZ.PEREM, raising=False)
    assert not PZ.vkl() and PZ.env_agenta() == {} and not PZ.vkl({PZ.PEREM: '  '})
    for f in ('0', '1', '2'):
        c = wk.Cfg.from_env({'TRIAL_READER': 'etazhi', 'TRIAL_ETAZHI_FURNISH': f})
        assert (c.etazhi_furnish, c.etazhi_nejroset) == (f != '0', f == '2')
    assert wk.Cfg.from_env({}).reader == 'legacy'
    zvali = []

    class R:
        returncode, stdout, stderr = 0, '', ''

    def run(cmd, **k):                                                # шаг подписей зовёт читателя, как раньше
        zvali.append(Path(cmd[2]).name)
        return R()
    monkeypatch.setattr(te.subprocess, 'run', run)
    ctx = te.Ctx(tmp_path / 'wd', {'dir': str(tmp_path)}, 'AbCdEfGhIjKlMnOp', _list(tmp_path), '', lambda _s: None, 10.0, sys.executable, slot=False)
    ctx.run.mkdir(parents=True)
    monkeypatch.setattr(te.Ctx, 'vdir', property(lambda self: tmp_path))
    te.labels5_step(ctx)
    te._komnaty_labels6(ctx)
    assert zvali == ['reader_v2.py', te.LABELS6]
    assert PZ.env_agenta() == {}                                      # агент — как раньше: к окружению раннера ничего не добавлено
    import uchetki
    monkeypatch.delenv('OPUS_AGENT_LIMIT_CMD', raising=False)
    monkeypatch.setattr(uchetki, 'best_numbers', lambda: (1, 2, 3, 4))
    assert te.limit_numbers() == (1, 2, 3, 4)


def test_vkl_vorker_bez_mebeli_i_foto(monkeypatch):
    for f in ('1', '2'):
        c = wk.Cfg.from_env({'TRIAL_READER': 'etazhi', 'TRIAL_ETAZHI_FURNISH': f, wk.POVTOR: '/zapisi'})
        assert (c.etazhi_furnish, c.etazhi_nejroset) == (False, False)          # мебели в записи нет — подтверждение без мебели
    with pytest.raises(ValueError, match='только на пути Этажей'):
        wk.Cfg.from_env({wk.POVTOR: '/zapisi'})                                  # прежний путь зовёт нейросеть — не запускаемся
    assert wk.POVTOR == PZ.PEREM


def test_z87n3_s7_povtor_zapisi_foto_zakazyvayutsya_tolko_pri_yavnom_vklyuchenii(monkeypatch):
    """Стенд (повтор записи) тоже заказывает фото тура, но только при явном `TRIAL_TOUR_WARM=1`: без него — как было (машины нет); воркер партнёров фото не берёт и в повторе."""
    from types import SimpleNamespace as NS
    monkeypatch.setenv(wk.POVTOR, '/zapisi')
    monkeypatch.setenv('TRIAL_TOUR_WARM', '0')
    assert wk.Worker._tour_mod(NS(cfg=NS(lane='try'))) is None                   # стенд без выключателя — платной машины нет
    monkeypatch.setenv('TRIAL_TOUR_WARM', '1')
    rt = wk.Worker._tour_mod(NS(cfg=NS(lane='try')))
    assert rt is not None and callable(rt.publish) and callable(rt.begin), 'повтор записи + WARM=1 — модуль фото тура отдан'
    assert wk.Worker._tour_mod(NS(cfg=NS(lane='partner'))) is None               # партнёрам фото тура нет и в повторе
    monkeypatch.delenv(wk.POVTOR)
    assert wk.Worker._tour_mod(NS(cfg=NS(lane='try'))) is rt, 'без повтора записи — как раньше'


def test_vkl_fon_vykl_i_vsem_detyam_zaglushka(monkeypatch):
    assert te.fon_vklyuchen({'TRIAL_AGENT_FON': '1'}) and not te.fon_vklyuchen({'TRIAL_AGENT_FON': '1', PZ.PEREM: '/zapisi'})
    for k in ('OPUS_AGENT_CLAUDE', 'OPUS_AGENT_LIMIT_CMD', 'TRIAL_WORKER_TOKEN'):
        monkeypatch.setenv(k, '')
    monkeypatch.setenv('TRIAL_READER', 'etazhi')
    assert wk.main(['--check']) == 2 and os.environ['OPUS_AGENT_CLAUDE'] == ''                # без переменной — окружение воркера то же
    monkeypatch.setenv(wk.POVTOR, '/zapisi')
    assert wk.main(['--check']) == 2                                                               # токена нет — выход, но окружение уже с заглушкой
    assert os.environ['OPUS_AGENT_CLAUDE'] == os.environ['OPUS_AGENT_LIMIT_CMD'] == PZ.ZAGLUSHKA   # комментарии и доработка зовут claude — получат отказ


def test_agent_step_peredayot_env_povtora():
    """agent_step зовёт раннер с `_env(ctx, VORONKA_DIR=…, **agent_five_env(), **PZ.env_agenta())` прямо в своём теле:
    договор снимка читает переменные именно из вызова `_env` в agent_step (prepush 9ba55f52e упал, когда вызов ушёл в помощника),
    а заглушка повтора должна дойти до раннера."""
    import ast
    sys.path.insert(0, str(Path(te.__file__).resolve().parents[1] / 'ops'))
    import snimok_dogovor as SD
    assert SD.proverka_repo(json.loads(Path(SD.DOGOVOR).read_text(encoding='utf-8'))) == []
    tree = ast.parse(Path(te.__file__).read_text(encoding='utf-8'))
    fn = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == 'agent_step')
    vyzovy = [n for n in ast.walk(fn) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == '_env']
    zvezdy = {ast.unparse(k.value) for c in vyzovy for k in c.keywords if k.arg is None}
    assert 'PZ.env_agenta()' in zvezdy and 'agent_five_env()' in zvezdy, zvezdy
