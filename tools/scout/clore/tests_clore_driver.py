#!/usr/bin/env python3
"""Драйвер Clore на подмене площадки, ssh и воркера (T-20261213-clore-driver, совет 330 §3.3). Ни сети, ни заказов, ни денег.
Главное: настоящий `trellis_trial.run()` проходит на машине Clore целиком — создать, дождаться образа, запустить воркер, сделать задание, снять."""
from __future__ import annotations

import base64
import glob
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time
import types
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.normpath(os.path.join(HERE, '..')))
sys.path.insert(0, os.path.normpath(os.path.join(HERE, '..', 'salad', 'trellis')))
import remlab_tmp  # noqa: E402

remlab_tmp.use('tests_clore_driver')
import clore_api as CA  # noqa: E402
import clore_driver as D  # noqa: E402

# Старые сценарии отбора проверяют сортировку и фильтры на небелых серверах: им нужна настройка tolko_belye=false. Боевое значение — true (владелец TG 6732),
# его и замок `create_order` держит tests_clore_tolko_belye.py.
import json as _json  # noqa: E402
_nast = _json.load(open(D.NASTROJKI, encoding='utf-8'))
D.NASTROJKI = os.path.join(tempfile.mkdtemp(prefix='nast-'), 'clore.json')
with open(D.NASTROJKI, 'w', encoding='utf-8') as _f:
    _json.dump({**_nast, 'tolko_belye': False}, _f)
from podmena import BaseMG, Chasy, FakeClore, FakeGW, FakeSSH, FakeSSHMulti, server  # noqa: E402
import trellis_trial as T  # noqa: E402

bad = 0
IMG = 'ghcr.io/x/y@sha256:' + 'a' * 64
GIB = 31.0
PREDEL = D.nastrojki()['zagruzka_max_min']              # боевой предел развёртывания из настроек (минут)


def ok(name, cond, extra=''):
    global bad
    print(('  ✓ ' if cond else '  ✗ ') + name + (f' — {extra}' if extra and not cond else ''))
    bad += 0 if cond else 1


def args(tmp, **kw):
    d = dict(donor='mesh-q-low-1', set=None, fail_streak=2, model='trellis2', image=IMG, inputs=tmp, skus=['a:1'], plan='1024:1', seed=42, decimation=500000, texture=2048, tier='low',
             cap=3.0, max_min=240, ready_min=90, health_min=60, stall_min=90, disk_min_gb=3.0, job_timeout=15, suffix='t1', out=os.path.join(tmp, 'out'), apply=True, stop_only=False)
    d.update(kw)
    return types.SimpleNamespace(**d)


def kar(papka):
    """Карантин: {сервер: [когда, почему, заказ]}."""
    return D.chitat_spisok(papka, 'karantin-spisok.txt')


def make_inputs(tmp):
    png = T.CORIGIN.placeholder_png(T.CORIGIN.example())
    open(os.path.join(tmp, 'a_1.rgba.png'), 'wb').write(png)
    json.dump({'a:1': {'input_png_sha256': hashlib.sha256(png).hexdigest(), 'origin': T.CORIGIN.example(), 'role': 'диван'}}, open(os.path.join(tmp, 'inputs.json'), 'w'))


def go(cap=3.0, smert_s=None, port_zanyat=False, obryv_tunnelya=False, stoit=False, srv=None, gib=GIB, smi='NVIDIA GeForce RTX 5090, 580.95.05', max_min=240, obraz_gib=None, spiski_do=None, **ck):
    tmp = tempfile.mkdtemp(prefix='cd-')
    make_inputs(tmp)
    for imya, tekst in (spiski_do or {}).items():                  # списки, какими они были до запуска (имя файла → текст)
        os.makedirs(os.path.join(tmp, 'clore'), exist_ok=True)
        with open(os.path.join(tmp, 'clore', imya), 'w', encoding='utf-8') as f:
            f.write(tekst)
    k = Chasy()
    c = FakeClore(k, **ck)
    ssh = FakeSSH(c, smert_s=smert_s, port_zanyat=port_zanyat, obryv_tunnelya=obryv_tunnelya, smi=smi)
    FakeGW.stoit, FakeGW.bases = stoit, []
    a = args(tmp, cap=cap, max_min=max_min)
    storozha = []
    m = D.CloreMashina(c, srv or server(), a.image, a.cap, D.name_of(a), ssh_factory=ssh, papka=os.path.join(tmp, 'clore'), storozh_start=storozha.append,
                       gateway_cls=FakeGW, clock=k, sleep=k.sleep, pub='ssh-ed25519 AAAA test', say_fn=lambda *x: None, puls=False, obraz_gib=obraz_gib)
    t0 = k()
    try:
        rc = D.zapusk(a, m, BaseMG(), hf_head=lambda p, t: 200, image_gib=gib)
    except Exception as e:  # noqa: BLE001
        rc = f'exc:{type(e).__name__}: {e}'
    sp = os.path.join(tmp, 'out', f'summary-{D.name_of(a)}.json')
    s = json.load(open(sp, encoding='utf-8')) if os.path.exists(sp) else {}
    return types.SimpleNamespace(rc=rc, c=c, ssh=ssh, m=m, a=a, s=s, tmp=tmp, storozha=storozha, min=(k() - t0) / 60.0)


print('[1] отбор машины и тело заказа')
PUSTO = tempfile.mkdtemp(prefix='cd-')     # пустые списки: настоящие из ~/remlab-logs/clore тесты не читают
ok('отбор: 31 ГБ по 1000 Мбит ≈ 4,4 мин; ожидание новой машины — 45 мин из настроек (владелец TG 6789)', abs(D.vremya_zagruzki_s(31, 1000) - 266.3) < 1 and D.nastrojki()['zagruzka_max_min'] == PREDEL == 45)
pula = [server(1, cena=20), server(2, cena=12, down=600), server(3, cena=12, down=900), server(4, cena=5, disk=60), server(5, cena=40)]
ok('выбор: дешевле, при равной цене быстрее вход; малый диск не берём', D.vybrat_server(pula, 1.0, papka=PUSTO)['id'] == 3)
ok('цена выше явного потолка — никого; без ключа потолок из настроек (с 17.12 16:36 его нет: cena_max_h 1000, владелец TG 6986)',
   D.vybrat_server(pula, 0.1, papka=PUSTO) is None and D.vybrat_server([server(5, cena=40)], 1.0, papka=PUSTO) is None
   and D.nastrojki()['cena_max_h'] >= 1000 and D.vybrat_server([server(5, cena=40)], papka=PUSTO)['id'] == 5 and D.vybrat_server([server(5, cena=14)], papka=PUSTO)['id'] == 5)


def zamer(sid, *down, **kw):
    s = server(sid, **kw)
    s['specs']['net']['test_history'] = [f'S|{1000 + i}|{d}|50' for i, d in enumerate(down)]
    return s


ok('вход — меньшее из медианы замеров и свежего', D.vhod_mbit(zamer(1, 916, 930, 902, 74.5, 566.8))['vhod'] == 566.8 and D.vhod_mbit(zamer(1, 100, 110, 120, 900, 950))['vhod'] == 120
   and D.vhod_mbit(server(1, down=700))['vhod'] == 700)
ok('вход ниже 100 Мбит не берём, 100 — берём; малая скорость образа по расчёту сама по себе не отсев', D.vybrat_server([zamer(1, 900, 900, 99)], papka=PUSTO) is None
   and D.vybrat_server([zamer(1, 100, 100, 100)], papka=PUSTO)['id'] == 1)
def reyt(sid, avg, cnt, **kw):
    return {**server(sid, **kw), 'rating': {'avg': avg, 'cnt': cnt}}


ok('рейтинг ≥4,0 при любом числе отзывов (отзывов ≥0)', D.vybrat_server([reyt(1, 3.9, 90, cena=5), reyt(2, 4.0, 1, cena=6), reyt(3, 4.5, 5, cena=12)], papka=PUSTO)['id'] == 2
   and D.vybrat_server([reyt(1, 3.9, 90, cena=5)], papka=PUSTO) is None)
spiski = tempfile.mkdtemp(prefix='cd-')
D.v_chernyj(spiski, 1, 'не развернулась')
D.v_chernyj(spiski, 1, 'повтор')
D.v_belyj(spiski, 3, 9.0)
D.v_belyj(spiski, 3, 5.6)
troe = [server(1, cena=5), server(2, cena=10), server(3, cena=12)]
ok('чёрный не берём, белый — первым, хоть и дороже; строка на сервер одна', D.vybrat_server(troe, papka=spiski)['id'] == 3 and list(D.chitat_spisok(spiski, D.CHERNYJ)) == [1]
   and D.chitat_spisok(spiski, D.BELYJ)[3][0] == '5.6' and open(os.path.join(spiski, D.CHERNYJ), encoding='utf-8').read().count('\n1\t') == 1)
obshchiy = tempfile.mkdtemp(prefix='cd-')
open(os.path.join(obshchiy, 'belyj-spisok.txt'), 'w', encoding='utf-8').write('# id\tдата\tчем проверен\n2\t13.12 13:18\tподнялась, воркер ответил\t1\n')
ok('общий белый список (.txt, пишут руками) тоже первым, хоть и дороже', D.vybrat_server(troe, papka=obshchiy)['id'] == 2 and D.vybrat_server(troe, papka=tempfile.mkdtemp(prefix='cd-'))['id'] == 1)
ok('белый не отсеивается по рейтингу и входу, а предел цены — как у всех', D.vybrat_server([dict(server(2, cena=10, down=50), rating={'cnt': 0, 'avg': 1.0})], papka=obshchiy)['id'] == 2
   and D.vybrat_server([server(2, cena=99)], 1.0, papka=obshchiy) is None and D.vybrat_server([server(9, cena=10, down=50)], papka=obshchiy) is None)
bylo_tolko = D.NASTROJKI
with open(os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'rules', 'clore.json')), encoding='utf-8') as f:     # настоящий файл, не копия для старых сценариев
    boevye = json.load(f)
ok('боевое значение tolko_belye — true (владелец TG 6732: Clore только из белого списка)', boevye['tolko_belye'] is True)
D.NASTROJKI = os.path.join(tempfile.mkdtemp(prefix='cd-'), 'clore.json')
with open(D.NASTROJKI, 'w', encoding='utf-8') as f:
    json.dump(dict(boevye, tolko_belye=True), f)
ok('только белые: белый берётся, а без свободных белых — никого, и это названо', D.vybrat_server(troe, papka=obshchiy)['id'] == 2
   and D.vybrat_server([server(1, cena=5)], papka=obshchiy) is None and D.vybrat_server(troe, papka=tempfile.mkdtemp(prefix='cd-')) is None
   and 'tolko_belye' in D.net_mashiny())
with open(D.NASTROJKI, 'w', encoding='utf-8') as f:
    json.dump(dict(boevye, tolko_belye='true'), f)
ok('значение строкой — не принимаем: действуют прежние настройки (только белые)', D.nastrojki()['tolko_belye'] is True)
D.NASTROJKI = bylo_tolko
os.environ[D.SREDA_TOLKO_BELYE] = '1'
ok('среда CLORE_TOLKO_BELYE=1: в этом прогоне только белые, хотя в файле false', D.nastrojki()['tolko_belye'] is True and json.load(open(bylo_tolko, encoding='utf-8'))['tolko_belye'] is False)
os.environ[D.SREDA_TOLKO_BELYE] = '0'
D.NASTROJKI = os.path.join(tempfile.mkdtemp(prefix='cd-'), 'clore.json')
with open(D.NASTROJKI, 'w', encoding='utf-8') as f:
    json.dump(dict(boevye, tolko_belye=True), f)
ok('среда не снимает ограничение: в файле true, в среде 0 — остаётся только белые', D.nastrojki()['tolko_belye'] is True)
D.NASTROJKI = bylo_tolko
del os.environ[D.SREDA_TOLKO_BELYE]
ok('без среды — как в файле (false)', D.nastrojki()['tolko_belye'] is False)
ok('числа отбора машин — из rules/clore.json', (boevye['karta'], boevye['disk_min_gb'], boevye['ram_min_gb'], boevye['mrl_min_ch']) == ('1x NVIDIA GeForce RTX 5090', 90, 32, 3))
D.NASTROJKI = os.path.join(tempfile.mkdtemp(prefix='cd-'), 'clore.json')
for klyuch, strogo in (('disk_min_gb', 10 ** 6), ('ram_min_gb', 10 ** 6), ('mrl_min_ch', 10 ** 6), ('karta', '1x NVIDIA GeForce RTX 9999')):
    with open(D.NASTROJKI, 'w', encoding='utf-8') as f:
        json.dump(dict(boevye, **{klyuch: strogo}), f)
    ok(f'{klyuch}: сменили в файле — отбор изменился без перезапуска', D.vybrat_server([server(1, cena=5)], papka=obshchiy) is None)
D.NASTROJKI = bylo_tolko
ok('с боевыми числами та же машина берётся', D.vybrat_server([server(1, cena=5)], papka=obshchiy)['id'] == 1)
ok('по умолчанию — как было: нет белых — берём любой не из чёрного', D.vybrat_server([server(1, cena=5)], papka=obshchiy)['id'] == 1 and 'tolko_belye' not in D.net_mashiny())
body = D.telo_zakaza(server(), IMG, 4, pub='ssh-ed25519 AAAA')
ok('в заказе только порт 22 по tcp и NVIDIA_VISIBLE_DEVICES', body['ports'] == {'22': 'tcp'} and body['env'] == {'NVIDIA_VISIBLE_DEVICES': 'all'} and body['autossh_entrypoint'] is True and body['ssh_key'] == 'ssh-ed25519 AAAA')
for env, imya in (({f'K{i}': 'v' for i in range(31)}, 'переменных > 30'), ({'A': 'x' * 1537}, 'значение > 1536'), ({f'K{i}': 'x' * 1500 for i in range(9)}, 'всего > 12288')):
    try:
        D.proverit_env(env)
        ok(f'env: {imya} — отказ', False)
    except D.CloreOtkaz:
        ok(f'env: {imya} — отказ', True)

print('[2] настоящий run() на машине Clore')
r = go()
ok('задание сделано, код 0, причина done', r.rc == 0 and r.s.get('stopped_by') == 'done' and r.s.get('failed') == 0 and [j['status'] for j in r.s.get('jobs', [])] == ['done'], f'{r.rc} {r.s.get("stopped_by")} {r.s.get("jobs")}')
ok('один create_order, номер взят из my_orders (не чужой), снят один раз', len(r.c.bodies) == 1 and r.m.oid == 501 and r.c.cancels == [501] and r.m.snyat_ok, f'{r.m.oid} {r.c.cancels}')
ok('чужой заказ не тронут', [o['id'] for o in r.c.orders] == [1])
tekst = json.dumps(r.c.bodies)
ok('в заказе Clore нет кода, токенов и паролей', not [x for x in ('TRIAL_WORKER_Z', 'hf_test', 'SEKRET-SALAD', 'PAROL-GHCR') if x in tekst])
src = r.ssh.files['/opt/w/worker.py']
ok('код воркера по ssh = свежий worker_source()', src == T.worker_source(), f'{len(src)} байт')
envsh = r.ssh.files['/opt/w/env.sh'].decode()
ok('env по ssh: MODEL и HF_TOKEN есть, кода и служебного Salad нет', 'export MODEL=trellis2' in envsh and 'export HF_TOKEN=hf_test' in envsh and 'TRIAL_WORKER_Z' not in envsh and 'DEPLOYMENT_EPOCH' not in envsh)
start = r.ssh.files['/opt/w/start.sh'].decode()
ok('подготовка Salad (pip-пин) сохранена, воркер стартует из файла', T.TRELLIS_PIP_PIN in start and 'exec python3 -u /opt/w/worker.py' in start)
ok('токен не попал ни в одну командную строку', not [x for x in r.ssh.cmds if 'hf_test' in x])
ok('шлюз — свой конец туннеля, ключ Salad на чужую машину не уходит', FakeGW.bases and all(b.startswith('http://127.0.0.1:') and k != 'SEKRET-SALAD' for b, k in FakeGW.bases), str(FakeGW.bases))
ok('деньги в сводке — с создания заказа (с комиссией), не с running', r.s.get('ploshchadka') == 'clore' and abs(r.s['cost_usd_est'] - r.m.trata()) < 0.001 and r.s['cost_usd_est'] > 0.1 + 0.5 * 300 / 3600)
ok('сторож-процесс запущен один раз, состояние помечено снятым', r.storozha == [r.m.path] and json.load(open(r.m.path, encoding='utf-8'))['snyat'] is True)
ok('после прогона карта и потолок run() возвращены как были', T.CARD['class_id'] != 'clore' and r.a.cap == 3.0)

print('[3] пути отказа — заказ всегда снят')
r = go(cancel_error='order_not_active')
ok('cancel отвечает order_not_active — это «уже снят», не тревога', r.rc == 0 and r.m.snyat_ok and r.c.cancels == [501], f'{r.rc} {r.c.cancels}')
r = go(lag=3)
ok('номер появился в my_orders не сразу — нашли, второго заказа нет', r.rc == 0 and len(r.c.bodies) == 1 and r.m.oid == 501, f'{r.rc} {r.m.oid}')
r = go(obryv=True)
ok('обрыв связи на create_order: заказ найден, второй не создаётся', r.rc == 0 and len(r.c.bodies) == 1 and r.c.cancels == [501], f'{r.rc} {len(r.c.bodies)} {r.c.cancels}')
r = go(zagruzka_s=19 * 60)
ok('загрузка 19 мин на быстрой сети — ждём (без формулы)', r.rc == 0 and r.s.get('stopped_by') == 'done', f'{r.rc} {r.s.get("stopped_by")} {r.min:.0f}')
r = go(zagruzka_s=10 ** 9)
ok('не развернулось за предел от заказа (45 мин, TG 6789) — снят и в чёрный список', r.rc == 1 and r.s.get('stopped_by') == 'obraz_ne_zagruzilsya' and r.m.snyat_ok and PREDEL - 0.5 < r.min < PREDEL + 2
   and list(D.chitat_spisok(r.m.papka, D.CHERNYJ)) == [7] and not D.chitat_spisok(r.m.papka, D.BELYJ), f'{r.s.get("stopped_by")} {r.min:.1f}')
r = go()
ok('развернулась быстро — в белый список с минутами', list(D.chitat_spisok(r.m.papka, D.BELYJ)) == [7] and float(D.chitat_spisok(r.m.papka, D.BELYJ)[7][0]) <= 10
   and not D.chitat_spisok(r.m.papka, D.CHERNYJ), str(D.chitat_spisok(r.m.papka, D.BELYJ)))
CH_TXT = '# сервер\tкогда\tпочему\tзаказ\n7\t26.12 14:04\tне поднялась за 45.0 мин\t11\n8\t26.12 15:00\tчужая\t12\n'
CH_TSV = '7\t20.12 10:00\tстарая запись\n'
KA_TXT = '# сервер\tкогда\tпочему\tзаказ\n7\t27.12 07:47\tне поднялась за 30.0 мин\t13\n'
r = go(spiski_do={'chernyj-spisok.txt': CH_TXT, 'chernyj-spisok.tsv': CH_TSV, 'karantin-spisok.txt': KA_TXT})
papka = r.m.papka
snyato = open(os.path.join(papka, D.SNYATO), encoding='utf-8').read() if os.path.exists(os.path.join(papka, D.SNYATO)) else ''
ok('поднялась — снята с чёрного (оба файла) и карантина, чужие строки на месте', r.rc == 0 and 7 not in CA.chernyj_spisok(papka) and 7 not in CA.karantin_spisok(papka)
   and 8 in CA.chernyj_spisok(papka) and '# сервер' in open(os.path.join(papka, 'chernyj-spisok.txt'), encoding='utf-8').read(), f'{r.rc} {sorted(CA.chernyj_spisok(papka))}')
ok('причина не теряется: «снята: поднялась <дата> заказ 501; из файла: прежняя запись» — по строке на файл', snyato.count('\n7\t') == 3 and 'снята: поднялась' in snyato and 'заказ 501' in snyato
   and 'не поднялась за 45.0 мин' in snyato and 'не поднялась за 30.0 мин' in snyato and 'старая запись' in snyato and 'chernyj-spisok.tsv' in snyato and 'karantin-spisok.txt' in snyato, snyato[:300])
ok('перед правкой — копии .bak-snyato (по файлу); замок Clore.ne_belyj её снова пропускает (быстрый подъём — она ещё и в белом)', len(glob.glob(os.path.join(papka, '*.bak-snyato-*'))) == 3
   and CA.Clore('k', papka_spiskov=papka).ne_belyj({'renting_server': 7}) is None, str(os.listdir(papka)))
r = go(spiski_do={'chernyj-spisok.txt': CH_TXT.replace('7\t26.12', '9\t26.12')})
ok('в чёрном другая машина, наша чистая — списки не тронуты, журнала и копий нет', r.rc == 0 and 8 in CA.chernyj_spisok(r.m.papka) and 9 in CA.chernyj_spisok(r.m.papka)
   and not os.path.exists(os.path.join(r.m.papka, D.SNYATO)) and not glob.glob(os.path.join(r.m.papka, '*.bak-snyato-*')))
r = go(zagruzka_s=10 ** 9, spiski_do={'karantin-spisok.txt': KA_TXT})
ok('НЕ поднялась (образ не скачан) — ни снятия, ни журнала «снята» (новый сбой: из карантина в чёрный, как раньше)', r.rc == 1 and 7 in CA.chernyj_spisok(r.m.papka)
   and not os.path.exists(os.path.join(r.m.papka, D.SNYATO)) and not glob.glob(os.path.join(r.m.papka, '*.bak-snyato-*')), f'{r.rc}')
for smi_, chto_ in (('NVIDIA GeForce RTX 5090, 550.120', 'драйвер старый'), ('NVIDIA GeForce RTX 3060, 580.95.05', 'карта не та'), (None, 'nvidia-smi молчит')):
    r = go(smi=smi_, spiski_do={'chernyj-spisok.txt': CH_TXT, 'chernyj-spisok.tsv': CH_TSV, 'karantin-spisok.txt': KA_TXT})
    pp = r.m.papka
    ok(f'ssh ответил, но {chto_} — «поднялась» не засчитана: остаётся в чёрном, записей «снята» и .bak нет, строки списков те же',
       r.s.get('stopped_by') == 'drayver_karty' and 7 in CA.chernyj_spisok(pp) and not os.path.exists(os.path.join(pp, D.SNYATO)) and not glob.glob(os.path.join(pp, '*.bak-snyato-*'))
       and open(os.path.join(pp, 'chernyj-spisok.txt'), encoding='utf-8').read() == CH_TXT and open(os.path.join(pp, 'chernyj-spisok.tsv'), encoding='utf-8').read() == CH_TSV
       and open(os.path.join(pp, 'karantin-spisok.txt'), encoding='utf-8').read() == KA_TXT and CA.Clore('k', papka_spiskov=pp).ne_belyj({'renting_server': 7}) is not None, f'{r.s.get("stopped_by")} {os.listdir(pp)}')
r = go(smi='NVIDIA GeForce RTX 5090, 550.120', spiski_do={'karantin-spisok.txt': KA_TXT})
ok('то же, но только в карантине: плохая карта — не снята, уходит в чёрный как повтор (не «вышла из списков»), записи «снята» нет',
   r.s.get('stopped_by') == 'drayver_karty' and 7 in CA.chernyj_spisok(r.m.papka) and not os.path.exists(os.path.join(r.m.papka, D.SNYATO)) and not glob.glob(os.path.join(r.m.papka, '*.bak-snyato-*')),
   f'{r.s.get("stopped_by")} {os.listdir(r.m.papka)}')
r = go(zagruzka_s=10 ** 9, status_s=300)
ok('Clore уже пишет «запущен», а контейнер молчит — всё равно ждём весь предел (живость по отклику)', r.s.get('stopped_by') == 'obraz_ne_zagruzilsya' and PREDEL - 0.5 < r.min < PREDEL + 2,
   f'{r.s.get("stopped_by")} {r.min:.1f}')
r = go(smert_s=700, stoit=True)
ok('машина замолчала — снята через 5 мин', r.s.get('stopped_by') == 'mashina_mertva' and r.m.snyat_ok and 15 < r.min < 20, f'{r.s.get("stopped_by")} {r.min:.1f}')
r = go(stoit=True)
ok('30 мин без хода — снята', r.s.get('stopped_by') == 'net_hoda_30_min' and r.m.snyat_ok and 34 < r.min < 40, f'{r.s.get("stopped_by")} {r.min:.1f}')
r = go(cap=0.22, zagruzka_s=10 ** 9)
ok('потолка денег нет: малый --cap машину не снимает — только предел развёртывания', r.s.get('stopped_by') == 'obraz_ne_zagruzilsya' and r.m.trata() > 0.22 and r.m.snyat_ok
   and PREDEL - 0.5 < r.min < PREDEL + 2 and r.a.cap == 0.22, f'{r.s.get("stopped_by")} {r.m.trata():.3f} {r.min:.1f} {r.a.cap}')
r = go(ne_sozdaet=True, obryv=True)
ok('обрыв и заказа так и нет — выходим, ничего чужого не снимаем', r.rc == 1 and r.c.cancels == [] and r.min < 10, f'{r.rc} {r.c.cancels} {r.min:.1f}')
r = go(otkaz='not_enough_money')
ok('площадка отказала в заказе — денег нет, отменять нечего', r.rc == 1 and r.c.cancels == [] and r.m.trata() == 0.0, f'{r.rc} {r.c.cancels}')
r = go(port_zanyat=True)
ok('на :8000 старый воркер из образа — отказ, старый код не используем', r.s.get('stopped_by') == 'port_8000_zanyat' and r.m.snyat_ok, f'{r.s.get("stopped_by")}')

r = go(obryv_tunnelya=True)
ok('туннель упал — поднят снова на той же машине, воркер второй раз не запускается', r.rc == 0 and len(r.ssh.tunnels) == 2 and sum('nohup' in x for x in r.ssh.cmds) == 1 and len(r.c.bodies) == 1,
   f'{r.rc} {len(r.ssh.tunnels)} {r.s.get("stopped_by")}')
k = Chasy()
c = FakeClore(k)
def cancel_zanyat(oid, prichina=None):
    c.cancels.append(oid)
    raise CA.CloreError('cancel_order: HTTP 200 code 3 server_busy')
c.cancel_order = cancel_zanyat
soobsch = []
m = D.CloreMashina(c, server(), IMG, 3.0, 'trial-x', papka=tempfile.mkdtemp(prefix='cd-'), storozh_start=lambda p: None, clock=k, sleep=k.sleep, say_fn=lambda *x: soobsch.append(' '.join(map(str, x))), puls=False)
m.telo_salad = T.build_body('trial-x', IMG, 'low', 'trellis2', 'hf_test', 'n', None)
m.sozdat()
ok('другой отказ cancel — снятие НЕ подтверждено, ❗ в журнал, состояние не помечено', m.snyat() is False and not m.snyat_ok and any('❗' in x for x in soobsch) and json.load(open(m.path, encoding='utf-8'))['snyat'] is False)
src, envsh, _start = D.paket(T.build_body('trial-x', IMG, 'low', 'pixal3d', 'hf_test', 'n', None, mv=True))
ok('«несколько фото»: по ssh едет код со списком весов mv и PIXAL3D_MV=1', src == T.worker_source(mv=True) and b'_MVW_S_KODOM = {' in src and 'export PIXAL3D_MV=1' in envsh)

print('[3б] свои ворота Clore и замена машины (владелец TG 5968/5970)')


def mashina(c, k, papka, srv=None, obraz=IMG, cap=3.0):
    m = D.CloreMashina(c, srv or server(), obraz, cap, 'trial-x', papka=papka, storozh_start=lambda p: None, clock=k, sleep=k.sleep, say_fn=lambda *x: None, puls=False)
    m.telo_salad = T.build_body('trial-x', obraz, 'low', 'trellis2', 'hf_test', 'n', None)
    return m


def otkaz(m):
    try:
        m.sozdat()
    except D.CloreOtkaz as e:
        return str(e)
    return ''


k = Chasy()
c = FakeClore(k)
papka = tempfile.mkdtemp(prefix='cd-')
m1 = mashina(c, k, papka, cap=5.0)
ok('заказ оформляется на часы аренды из настроек, не из денег', m1.chasy == 12, str(m1.chasy))
try:
    mashina(c, k, papka, cap=0.0)
    nol = ''
except D.CloreOtkaz as e:
    nol = str(e)
ok('с --cap 0 машина не создаётся', '--cap 0' in nol, nol)
m1.sozdat()
ok('вторая машина на той же основе — отказ до денег', 'заняты: 1 из 1' in otkaz(mashina(c, k, papka, srv=server(8))) and len(c.bodies) == 1)
m3 = mashina(c, k, papka, srv=server(9), obraz='ghcr.io/x/drugaya@sha256:' + 'b' * 64)
ok('другая основа — можно', otkaz(m3) == '' and len(c.bodies) == 2)
m1.snyat()
ok('после снятия на основе снова можно', otkaz(mashina(c, k, papka, srv=server(8))) == '' and len(c.bodies) == 3)
c.orders = [o for o in c.orders if o['si'] != 8]
ok('брошенное состояние (заказа в my_orders нет) основу не держит', otkaz(mashina(c, k, papka, srv=server(10))) == '')

_bylo = T.KD.ceiling_admit
T.KD.ceiling_admit = lambda *x, **kw: (False, 'Salad: живо 50, предел 50')
try:
    r = go()
    ok('предел машин Salad занят — Clore работает (свои ворота)', r.rc == 0 and len(r.c.bodies) == 1, f'{r.rc} {r.s.get("stopped_by")}')
    code, _resp, _n = T.KD.api_retry(types.SimpleNamespace(api=lambda *x: (200, {})), '', 'POST', {'replicas': 1}, 'trial-y', lambda *x: None)
    ok('для Salad ворота предела на месте', code == T.KD.CEILING_REFUSED)
finally:
    T.KD.ceiling_admit = _bylo


os.environ.pop('SALAD_ALERT_FILE', None)


def seriya(po_serveru=None, zanyatye=(), cap=2.0, papka=None, k=None, cancel_ne_prohodit=False, zagruzka_s=300, smi='NVIDIA GeForce RTX 5090, 580.95.05',
           potolok=None, c=None, mashin=1, predel_min=None, par=1, ssh=None):
    tmp = tempfile.mkdtemp(prefix='cd-')
    make_inputs(tmp)
    k = k or Chasy()
    if c is None:
        c = FakeClore(k, zagruzka_s=zagruzka_s)
        c.po_serveru, c.zanyatye = po_serveru or {}, set(zanyatye)
    if cancel_ne_prohodit:
        def ne(oid, prichina=None):
            c.cancels.append(oid)
            raise CA.CloreError('cancel_order: HTTP 200 code 3 server_busy')
        c.cancel_order = ne
    FakeGW.stoit, FakeGW.bases = False, []
    a = args(tmp, cap=cap)
    papka = papka or os.path.join(tmp, 'clore')
    rc = D.zapusk_seriya(a, c, BaseMG(), GIB, 1.0, hf_head=lambda p, t: 200, potolok_serii=potolok, zagruzka_max_min=predel_min, parallel_zakaz=par,
                         mashina_kw=dict(mashin=mashin, ssh_factory=ssh or FakeSSH(c, smi=smi), papka=papka, storozh_start=lambda p: None, gateway_cls=FakeGW, clock=k, sleep=k.sleep, say_fn=lambda *x: None, puls=False))
    return types.SimpleNamespace(rc=rc, c=c, a=a, papka=papka, k=k, servery=[b['renting_server'] for b in c.bodies])


r = seriya(po_serveru={7: 10 ** 9})
ok('первая не развернулась — снята, взята другая, работа сделана', r.rc == 0 and r.servery == [7, 8] and r.c.cancels == [501, 502] and [o['id'] for o in r.c.orders] == [1] and r.a.cap == 2.0,
   f'{r.rc} {r.servery} {r.c.cancels}')
r = seriya(zanyatye={7})
ok('площадка отказала в сервере — берём следующий', r.rc == 0 and r.servery == [8], f'{r.rc} {r.servery}')
def nastrojki_s(**kw):
    """Файл настроек как боевой, но с правкой: путь к нему. Подставляется в `D.NASTROJKI` (драйвер читает файл на каждой проверке)."""
    with open(D.NASTROJKI, encoding='utf-8') as f:
        d = json.load(f)
    put = os.path.join(tempfile.mkdtemp(prefix='cd-'), 'clore.json')
    with open(put, 'w', encoding='utf-8') as f:
        json.dump({**d, **kw}, f)
    return put


BOEVYE_NASTROJKI = D.NASTROJKI
D.NASTROJKI = nastrojki_s(zagruzka_koef=0)         # ниже, до «[3р]», проверяется прежнее поведение (общий предел, мерка потолков): срок по входу выключен
r = seriya(zagruzka_s=10 ** 9)
ok('не развернулась ни одна: перебор идёт до конца списка (предохранителя «3 подряд» нет), все сняты', r.rc == 1 and len(r.servery) > 3 and r.servery[:3] == [7, 8, 9] and len(r.c.cancels) == len(r.servery), f'{r.servery} {r.c.cancels}')
ok('все не развернувшиеся — в чёрном списке', sorted(D.chitat_spisok(r.papka, D.CHERNYJ)) == sorted(r.servery), f'{r.servery} {D.chitat_spisok(r.papka, D.CHERNYJ)}')
r2 = seriya(papka=r.papka, k=r.k)
ok('новая серия на той же папке: чёрные не берутся — заказов нет, ручного сброса не нужно', r2.servery == [], f'{r2.servery}')
r = seriya(zagruzka_s=10 ** 9, cap=0.35)
ok('деньги серию не обрывают: берутся все замены, траты в сводке все', len(r.servery) > 3 and len(r.a.popytki) == len(r.servery) and sum(p['usd'] for p in r.a.popytki) > 0.35, f'{r.servery} {r.a.popytki}')
r = seriya(po_serveru={7: 10 ** 9}, cancel_ne_prohodit=True)
ok('снятие не подтверждено — вторую машину не берём', r.servery == [7], f'{r.servery}')

print('[3п] явный потолок денег серии (директор 14.12, перерасход пробы 0,393 при разрешённых 0,2): ≥ потолка — новых не берём, живую снимаем')
r = seriya(po_serveru={7: 10 ** 9})                                 # без потолка: первая не развернулась, взята вторая — мерка для потолков ниже
pervaya = r.a.popytki[0]['usd']
r = seriya(po_serveru={7: 10 ** 9}, potolok=pervaya + 0.05)          # первая съела почти всё: остаток меньше комиссии заказа
ok('вторая машина при исчерпанном потолке не заказывается', r.servery == [7] and r.c.cancels == [501] and len(r.a.popytki) == 1, f'{r.servery} {r.a.popytki} {pervaya}')
r = seriya(po_serveru={7: 10 ** 9}, potolok=pervaya / 2)
ok('живую машину снимают, дойдя до потолка, и другую не берут', r.servery == [7] and r.c.cancels == [501] and [o['id'] for o in r.c.orders] == [1]
   and r.a.popytki[0]['prichina'] == 'potolok_deneg' and r.a.popytki[0]['usd'] <= pervaya / 2 + 0.05, f'{r.servery} {r.a.popytki}')
r = seriya(po_serveru={7: 10 ** 9}, potolok=50.0)
ok('потолок с запасом — замена идёт как без него', r.rc == 0 and r.servery == [7, 8], f'{r.rc} {r.servery}')
os.environ['CLORE_POTOLOK_SERII'] = f'{pervaya / 2:.3f}'              # так потолок приходит от конвейера (run.py --potolok)
try:
    r = seriya(po_serveru={7: 10 ** 9})
    ok('потолок из среды действует так же', r.servery == [7] and r.a.popytki[0]['prichina'] == 'potolok_deneg', f'{r.servery} {r.a.popytki}')
    os.environ['CLORE_POTOLOK_SERII'] = '0.000'
    r = seriya()
    ok('остаток потолка 0 — ни одного заказа', r.servery == [] and r.rc == 1, f'{r.servery}')
    os.environ['CLORE_POTOLOK_SERII'] = 'mnogo'
    try:
        seriya()
        upalo = False
    except ValueError:
        upalo = True
    ok('нечисло в потолке — не заказываем молча без потолка', upalo)
finally:
    os.environ.pop('CLORE_POTOLOK_SERII', None)

z = seriya(po_serveru={7: 10 ** 9}, cancel_ne_prohodit=True, potolok=50.0, mashin=2)          # снятие зависло: заказ жив и тратит
z2 = seriya(papka=z.papka, k=z.k, c=z.c, potolok=50.0, mashin=2)
ok('под потолком машина одна: пока снятие первой зависло, следующий прогон не заказывает (mashin=2)', len(z2.c.bodies) == 1 and z2.rc == 1, f'{z2.servery}')
z3 = seriya(papka=z.papka, k=z.k, c=z.c, mashin=2)
ok('без потолка вторую машину конвейеру можно, как было', len(z3.c.bodies) == 2, f'{z3.servery}')
put_zh = os.path.join(tempfile.mkdtemp(prefix='zh-'), 'zh.txt')
os.environ['CLORE_POTOLOK_ZHURNAL'] = put_zh
try:
    r = seriya(po_serveru={7: 10 ** 9})
finally:
    os.environ.pop('CLORE_POTOLOK_ZHURNAL', None)
stroki = [float(x) for x in open(put_zh, encoding='utf-8').read().split()]
ok('траты каждой машины пишутся в журнал потолка', len(stroki) == 2 and abs(sum(stroki) - sum(p['usd'] for p in r.a.popytki)) < 0.003, f'{stroki} {r.a.popytki}')

print('[3ч] части на Clore: сервер с быстрым входом под тяжёлый образ, свой предел развёртывания; сервер без цены (директор 14.12, otvet-55 §2)')
bystryj = server(31, cena=9)
medlennyj = dict(server(32, cena=4), specs={**server(32)['specs'], 'net': {'down': 400, 'up': 400}})
mp = tempfile.mkdtemp(prefix='cd-')
ok('образ 17,4 ГиБ: по замеру входа не успевает за 3 мин — не берём, хоть и дешевле; без предела берём дешёвый',
   D.vybrat_server([bystryj, medlennyj], papka=mp, obraz_gib=17.4, za_min=3)['id'] == 31 and D.vybrat_server([bystryj, medlennyj], papka=mp)['id'] == 32,
   str([D.vhod_mbit(x)['vhod'] for x in (bystryj, medlennyj)]))
r = seriya(zagruzka_s=10 ** 9, predel_min=9)
ceny = {s['id']: D.CA.cena_v_sutki(s) / 24.0 for s in r.c.marketplace()}
minut = (r.a.popytki[0]['usd'] - D.KOMISSIYA_USD) / ceny[r.a.popytki[0]['server']] * 60
ok('предел частей в настройках — 9 мин: заказ короче 10 мин без комиссии Clore', D.nastrojki()['chasti_zagruzka_max_min'] == 9 == D.CHASTI_ZAGRUZKA_MIN)
ok('свой предел 9 мин вместо общих 30: не встала — сняли около 9-й минуты и взяли другую', len(r.servery) >= 3 and r.c.cancels[:3] == [501, 502, 503] and len(r.c.cancels) == len(r.servery) and 8 <= minut < 10,
   f'{r.servery} {minut:.1f}')
ok('не поднялась за короткий предел — в карантин, не в чёрный; перебор продолжается', set(r.servery) == set(kar(r.papka)) and not D.CA.chernyj_spisok(r.papka), f'{kar(r.papka)} {D.CA.chernyj_spisok(r.papka)}')
D.NASTROJKI = BOEVYE_NASTROJKI
bez_ceny = dict(server(33), price={})
try:
    D.CloreMashina(FakeClore(Chasy()), bez_ceny, IMG, 1.0, 'x', papka=mp)
    otkaz = ''
except D.CloreOtkaz as e:
    otkaz = str(e)
ok('сервер без цены — понятный отказ, а не TypeError; отбор и описание на нём не падают', 'нет цены' in otkaz and D.vybrat_server([bez_ceny], papka=mp) is None
   and 'цены нет' in D.opisanie(bez_ceny, {}), otkaz)

print('[3р] срок отклика по входу (T-20261216-clore-pull, 16.12): образ 22 ГиБ на Clore 73285 (вход 665) ждали 29 мин; теперь снимаем за срок по входу и берём следующую')
GIB22 = 21.96
ok('боевое: срок по входу выключен (17.12, TG 6656) — новая машина ждётся общие 45 мин (владелец TG 6789), вход ≥100 прежний',
   D.srok_po_vhodu_s(server(7, down=665), GIB22) is None and D.nastrojki()['zagruzka_koef'] == 0 and D.nastrojki()['zagruzka_max_min'] == 45
   and D.nastrojki()['vhod_min_mbit'] == 100)
D.NASTROJKI = nastrojki_s(zagruzka_koef=1.0, zagruzka_zapas_min=2.0, zagruzka_min_min=5.0, zagruzka_verh_min=20.0)      # ниже проверяется сам расчёт срока по входу — правило включено числами 16.12


def srok(down, gib=GIB22, **kw):
    s = D.srok_po_vhodu_s(server(7, down=down), gib, {**D.nastrojki(), **kw})
    return None if s is None else s / 60.0


ok('срок: вход 665 → 6,7 мин (расчёт 4,7 + 2 запас); 468 → 8,7', abs(srok(665) - 6.73) < 0.05 and abs(srok(468) - 8.72) < 0.05, f'{srok(665)} {srok(468)}')
ok('срок не длиннее 20 мин (верхний порог настроек) и не короче нижнего порога', srok(150) == 20.0 and srok(916, zagruzka_min_min=8) == 8.0, f'{srok(150)} {srok(916, zagruzka_min_min=8)}')
ok('нет размера образа или правило выключено (zagruzka_koef 0) — срока по входу нет, остаётся общий предел', srok(665, None) is None and srok(665, zagruzka_koef=0) is None)
r = go(zagruzka_s=10 ** 9, srv=server(7, down=665), obraz_gib=GIB22)
ok('не откликнулась — снята на 7-й минуте, а не на 30-й; трата ≈ 0,16 вместо ≈ 0,40', r.s.get('stopped_by') == 'obraz_ne_zagruzilsya' and r.m.snyat_ok and 6.5 < r.min < 8 and r.m.trata() < 0.2,
   f'{r.s.get("stopped_by")} {r.min:.1f} мин {r.m.trata():.3f}')
ok('не поднялась за расчётный (ранний) срок — в карантин, не в чёрный (владелец TG 5717)', list(kar(r.m.papka)) == [7] and not D.chitat_spisok(r.m.papka, D.CHERNYJ), f'{kar(r.m.papka)} {D.chitat_spisok(r.m.papka, D.CHERNYJ)}')
r = go(zagruzka_s=int(6.5 * 60), srv=server(7, down=665), obraz_gib=GIB22)
ok('встала за 6,5 мин (в срок) — работает, в чёрный не пишем, машина — в белый список', r.rc == 0 and r.s.get('stopped_by') == 'done' and not D.chitat_spisok(r.m.papka, D.CHERNYJ)
   and list(D.chitat_spisok(r.m.papka, D.BELYJ)) == [7], f'{r.rc} {r.s.get("stopped_by")}')
r = go(zagruzka_s=10 ** 9, srv=server(7, down=665))
ok('размер образа неизвестен — прежнее поведение: общий предел 45 мин и чёрный список', PREDEL - 0.5 < r.min < PREDEL + 2 and list(D.chitat_spisok(r.m.papka, D.CHERNYJ)) == [7], f'{r.min:.1f}')
r = seriya(po_serveru={7: 10 ** 9})
minut_vsego = (r.k() - 1_000_000.0) / 60.0
ok('серия: первая молчит — за срок снята, взята вторая, всё вместе быстрее 15 мин (раньше 30 + 5)', r.rc == 0 and r.servery == [7, 8] and r.c.cancels == [501, 502] and minut_vsego < 15,
   f'{r.rc} {r.servery} {minut_vsego:.1f}')
ok('в серии первая — в карантине, вторая — нет', list(kar(r.papka)) == [7] and not D.chitat_spisok(r.papka, D.CHERNYJ), f'{kar(r.papka)}')

D.NASTROJKI = BOEVYE_NASTROJKI
print('[3к] держать машину (TG 2656): после прогона не снимаем, следующий прогон того же конвейера берёт тот же заказ')


def derzhim(papka=None, c=None, k=None, ssh=None, suffix='t1', derzhat=True, smert_s=None, osnova='k5', potolok=None):
    tmp = tempfile.mkdtemp(prefix='cd-')
    make_inputs(tmp)
    papka = papka or os.path.join(tmp, 'clore')
    k = k or Chasy()
    c = c or FakeClore(k)
    ssh = ssh or FakeSSH(c, smert_s=smert_s)
    FakeGW.stoit, FakeGW.bases = False, []
    a = args(tmp, suffix=suffix)
    storozha: list = []
    kw = dict(ssh_factory=ssh, papka=papka, storozh_start=storozha.append, gateway_cls=FakeGW, clock=k, sleep=k.sleep, pub='ssh-ed25519 AAAA test',
              say_fn=lambda *x: None, puls=False, osnova=osnova, mashin=1, derzhat=derzhat)
    rc = D.zapusk_seriya(a, c, BaseMG(), GIB, mashina_kw=kw, hf_head=lambda p, t: 200, potolok_serii=potolok)
    sp = os.path.join(tmp, 'out', f'summary-{D.name_of(a)}.json')
    s = json.load(open(sp, encoding='utf-8')) if os.path.exists(sp) else {}
    sost = [json.load(open(p, encoding='utf-8')) for p in sorted(glob.glob(os.path.join(papka, 'zakaz-*.json')))]
    return types.SimpleNamespace(rc=rc, c=c, k=k, ssh=ssh, a=a, s=s, papka=papka, sost=sost, storozha=storozha)


r1 = derzhim()
ok('прогон прошёл, заказ НЕ снят, состояние «держим, свободна»', r1.rc == 0 and r1.c.cancels == [] and len(r1.sost) == 1 and r1.sost[0]['derzhat'] and r1.sost[0]['svobodna']
   and not r1.sost[0]['snyat'] and r1.s.get('stop_verified') and r1.s.get('derzhim'), f'{r1.rc} {r1.c.cancels} {r1.sost}')
put = glob.glob(os.path.join(r1.papka, 'zakaz-*.json'))[0]
ok('гашение прогона (`--stop-only`) держимую не трогает', D.snyat_po_imeni(D.name_of(r1.a), r1.papka, lambda: r1.c, r1.k) == 0 and r1.c.cancels == [])
svob = r1.sost[0]
ok('свободная держимая: до 10 мин без работы держим, дальше — снимаем (TG 6241); обычную за молчащий драйвер — как было',
   D.reshenie_storozha(svob, svob['svobodna_s'] + 599, 10 ** 5) == '' and D.reshenie_storozha(svob, svob['svobodna_s'] + 600, 10 ** 5) == 'net_raboty'
   and D.reshenie_storozha(dict(svob, derzhat=False), r1.k() + 10 ** 5, 10 ** 5) == 'drayver_molchit', str(svob.get('svobodna_s')))
zanyata = dict(svob, svobodna=False, svobodna_s=None)
ok('занятая держимая с живым драйвером не снимается сколько угодно; пульс протух на 10 мин — работы нет',
   D.reshenie_storozha(zanyata, r1.k() + 10 ** 5, 10) == '' and D.reshenie_storozha(zanyata, r1.k(), 599) == '' and D.reshenie_storozha(zanyata, r1.k(), 600) == 'net_raboty')
cmds_do = len(r1.ssh.cmds)
r1.k.sleep(600)
r2 = derzhim(papka=r1.papka, c=r1.c, k=r1.k, ssh=r1.ssh, suffix='t2')
start = [x for x in r2.ssh.cmds[cmds_do:] if 'nohup' in x]
ok('второй прогон — тот же заказ, нового не создано; прежний воркер погашен, задания отодвинуты', r2.rc == 0 and len(r2.c.bodies) == 1 and r2.c.cancels == []
   and r2.s.get('order_id') == 501 and start and all('kill -TERM -$P' in x and 'mv "$d" "$d.$s"' in x and '/opt/w/pid' in x for x in start), f'{r2.rc} {len(r2.c.bodies)} {start[:1]}')
ok('деньги прогона — только новое время (с простоем), без повторного счёта и комиссии', 0 < r2.s['cost_usd_est'] and abs(r1.s['cost_usd_est'] + r2.s['cost_usd_est'] - r2.sost[0]['uchteno_usd']) < 0.005,
   f'{r1.s["cost_usd_est"]} {r2.s["cost_usd_est"]} {r2.sost[0]["uchteno_usd"]}')
r3 = derzhim(papka=r1.papka, c=r1.c, k=r1.k, ssh=r1.ssh, suffix='t3', derzhat=False)
ok('без «держать» чужой заказ не берём и второй машины на конвейер не заказываем', r3.rc == 1 and len(r3.c.bodies) == 1 and r3.c.cancels == [], f'{r3.rc} {len(r3.c.bodies)}')
ok('команда snyat чужой конвейер не трогает, свой — снимает и пишет расход', D.snyat_derzhimye('k3', r1.papka, lambda: r1.c, r1.k) == 0 and r1.c.cancels == []
   and D.snyat_derzhimye('k5', r1.papka, lambda: r1.c, r1.k) == 0 and r1.c.cancels == [501] and json.load(open(put, encoding='utf-8'))['snyat']
   and 'снят по команде' in open(os.path.join(r1.papka, 'rashod.tsv'), encoding='utf-8').read())
r4 = derzhim()
r4.ssh.smert_s = 0
r5 = derzhim(papka=r4.papka, c=r4.c, k=r4.k, ssh=r4.ssh, suffix='t2')
ok('держимая замолчала — мёртвую снимаем', 501 in r5.c.cancels, f'{r5.c.cancels}')

r6 = derzhim()
r6.c.orders[-1]['online'] = False
ok('сторож снимает держимую, только если Clore пишет «не на связи» дольше 5 мин', D.storozh(glob.glob(os.path.join(r6.papka, 'zakaz-*.json'))[0], r6.c, clock=r6.k, sleep=r6.k.sleep) == 0
   and r6.c.cancels == [501], f'{r6.c.cancels}')
def sost_put(r):
    return glob.glob(os.path.join(r.papka, 'zakaz-*.json'))[0]


# потолок денег сильнее «держать» (otvet-55 §2): иначе машина живёт дальше потолка
trata = derzhim().s['cost_usd_est']
r7 = derzhim(potolok=round(max(0.11, trata - 0.005), 3))
ok('развернулась, держать просили, остаток меньше трат — машина СНЯТА, не оставлена', r7.c.cancels == [501] and r7.sost[0]['snyat'] and not r7.sost[0]['svobodna']
   and not r7.s.get('derzhim') and r7.a.popytki[0]['prichina'] == 'potolok_deneg', f'{trata} {r7.c.cancels} {r7.sost[0]["svobodna"]} {r7.a.popytki}')
r8 = derzhim(potolok=round(trata + 0.01, 3))
ok('остатка не хватает на простой до сторожа — тоже снимаем', r8.c.cancels == [501] and r8.sost[0]['snyat'], f'{trata} {r8.c.cancels} {r8.a.popytki}')
r9 = derzhim(potolok=50.0)
ok('потолок с запасом — держим, как без него', r9.c.cancels == [] and r9.sost[0]['svobodna'] and r9.s.get('derzhim'), f'{r9.c.cancels}')


r7 = derzhim()
t_svob = r7.k()
ok('сторож свободной машины: снял через 10 мин без работы, расход строкой', D.storozh(sost_put(r7), r7.c, clock=r7.k, sleep=r7.k.sleep) == 0 and r7.c.cancels == [501]
   and 600 <= r7.k() - t_svob <= 700 and 'снят: нет работы' in open(os.path.join(r7.papka, 'rashod.tsv'), encoding='utf-8').read(), f'{r7.c.cancels} {r7.k() - t_svob}')
r8 = derzhim()
ok('cron `prostoj` (сторож умер): раньше срока не трогает', D.snyat_prostaivayushchie(r8.papka, lambda: r8.c, r8.k) == 0 and r8.c.cancels == [])
r8.k.sleep(601)
ok('cron `prostoj`: после срока снимает и второй раз уже не зовёт площадку', D.snyat_prostaivayushchie(r8.papka, lambda: r8.c, r8.k) == 0 and r8.c.cancels == [501]
   and D.snyat_prostaivayushchie(r8.papka, lambda: 1 / 0, r8.k) == 0 and json.load(open(sost_put(r8), encoding='utf-8'))['snyat'], f'{r8.c.cancels}')
r9 = derzhim()
r9.k.sleep(601)
zapis = json.load(open(sost_put(r9), encoding='utf-8'))
vzyata = D.vzyat_derzhimuyu(r9.papka, zapis['osnova'], zapis['obraz'], r9.c, r9.k)
ok('машину успел взять следующий прогон — снятие под замком перечитывает и не трогает', vzyata and D.snyat_bez_raboty(sost_put(r9), r9.c, r9.k) is None and r9.c.cancels == [],
   f'{r9.c.cancels}')
komandy = [D.komanda_starta('m'), D.komanda_starta('m', smenit=True)]
ok('команды запуска воркера разбираются оболочкой (sh и bash)', all(subprocess.run([sh, '-n', '-c', k]).returncode == 0 for k in komandy for sh in ('sh', 'bash')))

print('[3з] предела времени прогона нет (директор 13.12, TG 5910): --max-min 1 не снимает, снимает только «без хода»')
r = go(stoit=True, max_min=1)
ok('машина стоит без хода — снята через 30 мин по «без хода», а не на 1-й минуте', r.s.get('stopped_by') == 'net_hoda_30_min' and r.min > 30, f'{r.s.get("stopped_by")} {r.min:.1f}')

print('[3ж] расход строкой раз в час и при снятии (TG 6165)')
bylo, D.RASHOD_KAZHDYE_S = D.RASHOD_KAZHDYE_S, 300
try:
    r = go(stoit=True)
finally:
    D.RASHOD_KAZHDYE_S = bylo
stroki = [x.split('\t') for x in open(os.path.join(r.m.papka, 'rashod.tsv'), encoding='utf-8').read().splitlines() if not x.startswith('#')]
dengi = [float(x[5]) for x in stroki]
ok('строка раз в срок и одна при снятии, суммы растут, последняя — итог заказа', D.RASHOD_KAZHDYE_S == 3600 and len(stroki) >= 4 and [x[6] for x in stroki[:-1]] == ['идёт'] * (len(stroki) - 1)
   and stroki[-1][6].startswith('снят') and dengi == sorted(dengi) and abs(dengi[-1] - r.m.trata()) < 0.001, f'{stroki} {r.m.trata()}')

print('[3е] чёрный список (директор 13.12): общий .txt и прежний .tsv, отсев в podhodyat, драйвер дописывает в .txt')
sp = tempfile.mkdtemp(prefix='cd-')
open(os.path.join(sp, 'chernyj-spisok.tsv'), 'w', encoding='utf-8').write('# старое\n1\t13.12 10:30\tне встал\n')
open(os.path.join(sp, 'chernyj-spisok.txt'), 'w', encoding='utf-8').write('# общий\n2 образ не встал\n\nбез номера\n')
chetyre = [server(i, cena=4 + i) for i in (1, 2, 3, 4)]
ok('podhodyat отбрасывает номера из обоих файлов', [x['id'] for x in D.CA.podhodyat(chetyre, papka=sp)] == [3, 4] and D.vybrat_server(chetyre, papka=sp)['id'] == 3)
D.v_chernyj(sp, 1, 'повтор из .tsv')
D.v_chernyj(sp, 3, 'образ не развернулся за 30 мин')
novye = open(os.path.join(sp, 'chernyj-spisok.txt'), encoding='utf-8').read()
ok('дописывает в .txt, известный из .tsv не дублирует; следующий выбор — без него', '\n3\t' in novye and '\n1\t' not in novye and D.vybrat_server(chetyre, papka=sp)['id'] == 4)

print('[3д] карта после входа (TG 2479): драйвер не тот — снять, в карантин, взять другую')
r = go(smi='NVIDIA GeForce RTX 5090, 550.120')
ok('старый драйвер — машина снята, в карантине, не в белом, воркер не запускался', r.s.get('stopped_by') == 'drayver_karty' and r.m.snyat_ok and list(kar(r.m.papka)) == [7] and not D.chitat_spisok(r.m.papka, D.CHERNYJ)
   and not D.chitat_spisok(r.m.papka, D.BELYJ) and not any('nohup' in x for x in r.ssh.cmds), f'{r.s.get("stopped_by")} {r.ssh.cmds}')
r = go(smi=None)
ok('nvidia-smi падает 3 раза — машина негодна', r.s.get('stopped_by') == 'drayver_karty' and sum(x.startswith('nvidia-smi') for x in r.ssh.cmds) == 3, f'{r.s.get("stopped_by")}')
r = seriya(smi={7: 'NVIDIA GeForce RTX 5090, 550.120'})
ok('в серии вместо негодной берётся следующая, работа сделана', r.rc == 0 and r.servery == [7, 8] and r.c.cancels == [501, 502], f'{r.rc} {r.servery} {r.c.cancels}')
cu = [{**server(1, cena=5), 'cuda_version': '12.4'}, {**server(2, cena=10), 'cuda_version': '13.5'}, server(3, cena=12)]
ok('CUDA из карточки ниже 12.8 — не берём; без версии в карточке — не отсев', D.vybrat_server(cu, papka=PUSTO)['id'] == 2 and D.vybrat_server(cu[2:], papka=PUSTO)['id'] == 3)

print('[3в] настройки перечитываются на каждой проверке (владелец TG 6060)')
bylo_nast = D.NASTROJKI
svoi = os.path.join(tempfile.mkdtemp(prefix='cd-'), 'clore.json')


def postavit(**kw):
    with open(bylo_nast, encoding='utf-8') as f:
        d = json.load(f)
    with open(svoi, 'w', encoding='utf-8') as f:
        json.dump({**d, **kw}, f)


def po_hodu(pole, znachenie_, cherez_min):
    """Прогон, где через `cherez_min` после старта меняют одно число в файле."""
    postavit()
    D.NASTROJKI = svoi
    bylo_sleep, t = Chasy.sleep, {}

    def sleep(k, s):
        t.setdefault('t0', k())
        bylo_sleep(k, s)
        if k() - t['t0'] >= cherez_min * 60:
            postavit(**{pole: znachenie_})

    Chasy.sleep = sleep
    try:
        return go(zagruzka_s=10 ** 9)
    finally:
        Chasy.sleep, D.NASTROJKI = bylo_sleep, bylo_nast


r = po_hodu('zagruzka_max_min', 8, 5)
ok('предел сменили с 30 на 8 мин посреди ожидания — снят на 8-й', r.s.get('stopped_by') == 'obraz_ne_zagruzilsya' and 7.5 < r.min < 10, f'{r.s.get("stopped_by")} {r.min:.1f}')
r = po_hodu('zagruzka_max_min', 45, 5)
ok('предел подняли до 45 — ждём дольше прежних 30', r.s.get('stopped_by') == 'obraz_ne_zagruzilsya' and 44.5 < r.min < 47, f'{r.s.get("stopped_by")} {r.min:.1f}')
postavit(zagruzka_max_min=5)
D.NASTROJKI = svoi
st0 = {'cena_h': 0.5, 't0': 0.0, 'zagruzka_max_s': 1800.0, 'zagruzhen': False}
korotko = D.reshenie_storozha(st0, 601, 10)
postavit(zagruzka_max_min=60)
dolshe = D.reshenie_storozha(st0, 601, 10)
with open(svoi, 'w', encoding='utf-8') as f:
    f.write('{ правят')
slomano = D.reshenie_storozha(st0, 601, 10)
D.NASTROJKI = bylo_nast
ok('сторож берёт предел из файла на каждой проверке; недописанный файл — прежние числа', korotko == 'obraz_ne_zagruzilsya' and dolshe == '' and slomano == '',
   f'{korotko!r} {dolshe!r} {slomano!r}')

print('[4] сторож-процесс (умер сам драйвер)')
st = {'cena_h': 0.5, 't0': 0.0, 'zagruzka_max_s': 600.0, 'zagruzhen': True}
ok('держим, пока пульс свежий', D.reshenie_storozha(st, 3600, 10) == '')
ok('пульс протух — снять', D.reshenie_storozha(st, 3600, 601) == 'drayver_molchit')
ok('часы и деньги сами по себе — не повод: через 4 ч с живым драйвером не снимаем', D.reshenie_storozha(st, 4 * 3600, 10) == '')
ok('образ так и не загрузился — снять (с запасом после драйвера)', D.reshenie_storozha({**st, 'zagruzhen': False}, PREDEL * 60 + 301, 10) == 'obraz_ne_zagruzilsya' and D.reshenie_storozha({**st, 'zagruzhen': False}, PREDEL * 60 + 200, 10) == '')
k = Chasy()
c = FakeClore(k, cancel_error='')
c.create_order({'renting_server': 7})
tmp = tempfile.mkdtemp(prefix='cd-')
p = os.path.join(tmp, 'z.json')
D.zapisat_json(p, {**st, 'order_id': None, 'server': 7, 't0': k(), 'snyat': False})
D.tronut(p + '.puls')
os.utime(p + '.puls', (k() - 700, k() - 700))
ok('номера в состоянии нет — находит по серверу и снимает только свой', D.storozh(p, c, clock=k, sleep=k.sleep) == 0 and c.cancels == [501] and [o['id'] for o in c.orders] == [1], str(c.cancels))

print('[5] «части» (общий набор kit_driver) на Clore: тот же parts_trial, карта 4090, ключ Salad никуда не уходит')
sys.path.insert(0, os.path.normpath(os.path.join(HERE, '..', 'salad', 'parts')))
import kit_driver as KD  # noqa: E402
import kit_worker as KW  # noqa: E402
import parts_trial as PT  # noqa: E402

PT.check_faces = lambda glb, faces: {'count_ok': True, 'order_ok': True, 'adj_agree': 1.0}      # настоящая мерка — в test_shag_chasti


class PartsGW(FakeGW):
    def call(self, method, path, body=None, timeout=60, raw=False):
        if path == '/health':
            self.n += 1
            return 200, {'phase': 'ready' if self.n >= 3 else 'loading', 'version': 'v', 'model': 'partllm', 'load_s': 1}
        if path == '/run':
            self.jobs[body['job_id']] = 'done'
            return 202, {}
        if path.startswith('/job/'):
            return 200, {'state': 'done', 'results': [{'rc': 0, 'sec_cold': 5, 'n_parts': 3}]}
        if path.startswith('/file/'):
            return 200, b'FAJL'
        return 404, {}


class SaladMG(BaseMG):
    API = 'https://salad.invalid/projects/p'

    def gpu_items(self):
        return [{'name': PT.CARD, 'id': 'x', 'prices': [{'priority': 'low', 'price': 0.2}]}]


def chasti(argv, c, papka, smi='NVIDIA GeForce RTX 4090, 580.95.05', ssh=None, slova=None):
    k = c.k
    ssh = ssh or FakeSSH(c, smi=smi)
    zaprosy, bylo_get, bylo_mg = [], KD._get_json, sys.modules.get('migrate_groups')
    KD._get_json = lambda url, h: zaprosy.append(url) or {}
    sys.modules['migrate_groups'] = SaladMG()
    try:
        rc = D.parts(argv, klient=lambda: c, mashina_kw=dict(ssh_factory=ssh, papka=papka, storozh_start=lambda p: None, gateway_cls=PartsGW, clock=k, sleep=k.sleep,
                                                             pub='ssh-ed25519 AAAA test', say_fn=lambda *x: (slova if slova is not None else []).append(' '.join(map(str, x))), puls=False),
                     image_check=lambda img, auth: (True, 'ok', 8.0), slot_check=lambda: None)
    finally:
        KD._get_json = bylo_get
        sys.modules.pop('migrate_groups', None)
        if bylo_mg is not None:
            sys.modules['migrate_groups'] = bylo_mg
    return types.SimpleNamespace(rc=rc, c=c, ssh=ssh, zaprosy=zaprosy)


tmp = tempfile.mkdtemp(prefix='cd-')
open(os.path.join(tmp, 'a.glb'), 'wb').write(b'glb')
json.dump([{'sid': 'a_1', 'path': os.path.join(tmp, 'a.glb'), 'role': 'диван'}], open(os.path.join(tmp, 'items.json'), 'w'))
papka, out = os.path.join(tmp, 'clore'), os.path.join(tmp, 'out')
c = FakeClore(Chasy())
s4090 = server(21, cena=8.0)
s4090['specs']['gpu'] = '1x NVIDIA GeForce RTX 4090'
c.servers = [server(7, cena=5.0), s4090]                                    # 5090 дешевле, но образ частей на ней не работает
klyuchi = ['--model', 'partllm', '--image', IMG, '--items', os.path.join(tmp, 'items.json'), '--out', out, '--suffix', 't9', '--cap', '0.3', '--max-meshes', '1', '--apply']
r = chasti(klyuchi, c, papka)
sp = os.path.join(out, 'summary-trial-parts-partllm-t9.json')
s = json.load(open(sp, encoding='utf-8')) if os.path.exists(sp) else {}
ok('проба прошла: задание сделано, метки скачаны, машина снята', r.rc == 0 and os.path.isfile(os.path.join(out, 'a_1', 'faces.npy')) and c.cancels == [501] and s.get('stop_verified') is True,
   f'rc={r.rc} {s.get("stopped_by")} {c.cancels}')
ok('взята 4090 из профиля, а не 5090 из настроек', [b['renting_server'] for b in c.bodies] == [21], str([b['renting_server'] for b in c.bodies]))
ok('в сводке — Clore и настоящие деньги с заказа', s.get('ploshchadka') == 'clore' and s.get('cost_usd_est', 0) > 0, str({x: s.get(x) for x in ('ploshchadka', 'cost_usd_est')}))
fajly = {os.path.basename(p): v for p, v in r.ssh.files.items()}
ok('на машину уехали загрузчик набора и код в env; ключа Salad там нет', fajly.get('worker.py') == KW.BOOT.encode() and b'KIT_WORKER_Z=' in fajly.get('env.sh', b'')
   and b'SEKRET-SALAD' not in b''.join(fajly.values()) and 'SEKRET-SALAD' not in json.dumps(c.bodies))
ok('за ценами к площадке с ключом Salad не ходили', not r.zaprosy, str(r.zaprosy))
ok('--stop-only по тому же суффиксу: снимать нечего — подтверждено', D.parts([*klyuchi[:-1], '--stop-only'], klient=lambda: c, mashina_kw=dict(papka=papka)) == 0)

print('[3б] части на открытом базовом образе: веса и пакеты ставит скрипт по ssh (директор 14.12, otvet-59 §3)')
baza = D.nastrojki()['chasti_baza']
skript = open(os.path.join(D.os.path.dirname(D.__file__), '..', baza['skript']), 'rb').read()
ok('заказан открытый образ, а не закрытый 17 ГБ; скрипт из репозитория уехал, окружение образа задано',
   c.bodies[0]['image'] == baza['obraz'] and baza['obraz'].startswith('pytorch/pytorch:') and fajly.get('ustanovka.sh') == skript
   and b"export MODEL=partllm\n" in fajly.get('env.sh', b'') and b'export MODEL_PATH=/opt/weights/partllm' in fajly.get('env.sh', b''), c.bodies[0]['image'])

stroki_ust = [s for s in skript.decode().splitlines() if 'pip install' in s and '--no-deps' not in s and not s.startswith('#')]
ok('каждая установка пакетов — с файлом ограничений (версии образа Salad), torch — тот же, что в базовом образе',
   len(stroki_ust) == 3 and all('-c "$OGR"' in s for s in stroki_ust) and b'transformers==4.57.3' in skript and b'spconv-cu120==2.3.6' in skript
   and f"torch=={baza['obraz'].split(':')[1].split('-')[0]} ".encode() in skript, stroki_ust)


class UstSSH(FakeSSH):
    def __init__(self, c, itog='ok', minut=8, **kw):
        super().__init__(c, smi='NVIDIA GeForce RTX 4090, 580.95.05', **kw)
        self.itog, self.minut, self.nachalo, self.vorker_na = itog, minut, None, None

    def run(self, cmd, stdin=None, timeout=120):
        if cmd == D.USTANOVKA_SOSTOYANIE and self.zhiva():
            self.nachalo = self.nachalo or self.clore.k()
            if self.clore.k() - self.nachalo < self.minut * 60:
                return 0, 'idet\nZAMER пакеты системы: 40 с от начала установки\n'
            return 0, self.itog + '\nZAMER пакеты системы: 40 с от начала установки\nZAMER веса: 9400 МиБ за 100 с = 788 Мбит/с\n'
        if 'start.sh > /var/log' in cmd:
            self.vorker_na = self.clore.k()
        return super().run(cmd, stdin=stdin, timeout=timeout)


def ustanovka(**kw):
    t = tempfile.mkdtemp(prefix='cd-')
    c2 = FakeClore(Chasy())
    c2.servers = [s4090]
    ssh, slova = UstSSH(c2, **kw), []
    kl = [*klyuchi]
    kl[kl.index('--out') + 1] = os.path.join(t, 'out')
    kl[kl.index('--cap') + 1] = '1.0'
    r = chasti(kl, c2, os.path.join(t, 'clore'), ssh=ssh, slova=slova)
    return r, '\n'.join(slova)


r2, log = ustanovka(minut=8)
ok('установка 8 мин (дольше 5 мин «молчит»): машину не сняли, воркер запущен после неё, задание сделано',
   r2.rc == 0 and len(r2.c.bodies) == 1 and r2.ssh.vorker_na is not None and r2.ssh.vorker_na - r2.ssh.nachalo >= 8 * 60, f'rc={r2.rc} {len(r2.c.bodies)} {log[-600:]}')
ok('замер скорости весов — в логе драйвера, каждая строка один раз', log.count('788 Мбит/с') == 1 and log.count('пакеты системы') == 1, log[-600:])
r3, log = ustanovka(itog='sboy', minut=1)
ok('установка упала: машина снята, воркер не запускался, вторую не заказываем',
   r3.rc != 0 and len(r3.c.bodies) == 1 and r3.c.cancels == [501] and r3.ssh.vorker_na is None and 'установка не вышла' in log, f'rc={r3.rc} {r3.c.cancels} {log[-600:]}')
r4, log = ustanovka(minut=10 ** 6)
ok('установка зависла: по пределу ustanovka_max_min машину снимаем', len(r4.c.bodies) == 1 and r4.c.cancels == [501] and 'установка не вышла' in log
   and r4.c.k() - r4.ssh.nachalo < (baza['ustanovka_max_min'] + 4) * 60, f'{r4.c.cancels} {(r4.c.k() - r4.ssh.nachalo) / 60:.1f} мин')

# — «по 3 одновременно» (владелец TG 6782) —
def po3(po_serveru=None, otvet=None, zanyatye=(), **kw):
    k = Chasy()
    c = FakeClore(k, zagruzka_s=300)
    c.po_serveru, c.zanyatye = po_serveru or {}, set(zanyatye)
    return seriya(c=c, k=k, par=3, ssh=FakeSSHMulti(c, otvet=otvet), **kw)


ok('в боевом файле настроек «по 3»', D.nastrojki()['parallel_zakaz'] == 3, str(D.nastrojki().get('parallel_zakaz')))
r = po3(po_serveru={7: 10 ** 9, 8: 120, 9: 10 ** 9})
ok('заказаны сразу 3 лучших сервера', r.servery[:3] == [7, 8, 9], str(r.servery))
ok('поднялась вторая из группы: работа сделана на ней, остальные сняты, заказов не осталось',
   r.rc == 0 and len(r.servery) == 3 and sorted(r.c.cancels) == [501, 502, 503] and [o['id'] for o in r.c.orders] == [1], f'{r.rc} {r.servery} {r.c.cancels}')
ok('соседи сняты сразу, раньше самой поднявшейся (не по сроку)', r.c.cancels.index(501) < r.c.cancels.index(502) and r.c.cancels.index(503) < r.c.cancels.index(502), str(r.c.cancels))
ok('поднявшаяся — не в чёрном списке', 8 not in D.chitat_spisok(r.papka, D.CHERNYJ), str(D.chitat_spisok(r.papka, D.CHERNYJ)))

r = po3(po_serveru={7: 100, 8: 10 ** 9, 9: 10 ** 9})
ok('поднялась основная (первая в списке): соседи сняты, работа сделана', r.rc == 0 and sorted(r.c.cancels) == [501, 502, 503] and r.c.cancels[-1] == 501 and not r.c.orders[1:], f'{r.rc} {r.c.cancels}')

r = po3(po_serveru={7: 10 ** 9, 8: 10 ** 9, 9: 10 ** 9}, otvet={7: 'Connection reset by peer'})
ok('ни одна из трёх за срок: все три — в чёрный список, взят следующий',
   {7, 8, 9} <= set(D.chitat_spisok(r.papka, D.CHERNYJ)) and 10 in r.servery and r.rc == 0, f'{r.servery} {D.chitat_spisok(r.papka, D.CHERNYJ)} rc={r.rc}')
ok('в чёрном списке — причина с диагностикой машины', 'Connection reset' in open(os.path.join(r.papka, D.CHERNYJ), encoding='utf-8').read() or 'не отвечает на обмен ключами' in open(os.path.join(r.papka, D.CHERNYJ), encoding='utf-8').read(),
   open(os.path.join(r.papka, D.CHERNYJ), encoding='utf-8').read()[-500:])
p0 = r.a.popytki[0]
ok('трата основной и каждого соседа учтена в сводке попыток, у каждой — диагноз',
   p0['usd'] > 0 and len(p0['sosedi']) == 2 and all(s['usd'] > 0 and s['diagnoz'] for s in p0['sosedi']) and p0['diagnoz'], str(r.a.popytki))
rashod = open(os.path.join(r.papka, D.RASHOD), encoding='utf-8').read() if os.path.exists(os.path.join(r.papka, D.RASHOD)) else ''
ok('в журнале расхода — строка по каждой снятой машине', all(f'\t{s}\t' in rashod for s in (7, 8, 9)), rashod[-600:])

r = po3(zanyatye={8})
ok('площадка отказала в одном сервере группы — остальные работают', r.rc == 0 and 8 not in r.servery, f'{r.rc} {r.servery}')

r = seriya(par=3, potolok=5.0)
ok('под явным потолком денег — по одной, не по три', len(r.servery) == 1 and r.servery == [7], str(r.servery))
r = seriya(par=1, po_serveru={7: 10 ** 9})
ok('parallel_zakaz=1 — прежнее поведение, по одной', r.servery == [7, 8], str(r.servery))

print('[3т] по умолчанию — по 3 заказа сразу, потолка денег на поиск машины нет (владелец TG 4654: «правило в код»)')
_nast_do = D.NASTROJKI
with open(_nast_do, encoding='utf-8') as _f:
    _d = json.load(_f)
_d.pop('parallel_zakaz', None)
_put = os.path.join(tempfile.mkdtemp(prefix='cd-'), 'clore.json')
with open(_put, 'w', encoding='utf-8') as _f:
    json.dump(_d, _f)
D.NASTROJKI = _put
ok('в коде по умолчанию 3 заказа (ключа parallel_zakaz в настройках нет)', D.nastrojki()['parallel_zakaz'] == 3 == D.PARALLEL_ZAKAZ_PO_UMOLCHANIYU, str(D.nastrojki().get('parallel_zakaz')))
os.environ.pop('CLORE_POTOLOK_SERII', None)
ok('без --potolok (ни ключа, ни среды) предела денег нет', D.potolok_serii_zadan(None) is None)
_k = Chasy()
_c = FakeClore(_k, zagruzka_s=300)
_c.po_serveru = {7: 10 ** 9, 8: 120, 9: 10 ** 9}
r = seriya(c=_c, k=_k, par=None, ssh=FakeSSHMulti(_c))
ok('по умолчанию заказаны сразу 3 лучших сервера', r.servery[:3] == [7, 8, 9], str(r.servery))
ok('первая поднялась → две другие сняты, работа сделана', r.rc == 0 and sorted(r.c.cancels) == [501, 502, 503] and [o['id'] for o in r.c.orders] == [1], f'{r.rc} {r.c.cancels}')
r = seriya(par=None, zagruzka_s=10 ** 9)
ok('без потолка поиск не останавливается: ни одна не поднялась, потрачено больше 1 долл. — берутся новые, все сняты',
   r.rc == 1 and len(r.servery) > 3 and len(r.c.cancels) == len(r.servery) and sum(p['usd'] for p in r.a.popytki) > 1.0, f'{r.rc} {r.servery} {r.a.popytki[:1]}')
r = seriya(par=None, potolok=5.0)
ok('явный потолок (проба) по-прежнему — по одной машине', r.servery == [7], str(r.servery))
D.NASTROJKI = _nast_do

print('[6] чёрный только за общий предел и по слову, остальное — карантин (владелец TG 5717, 20.12)')
cherny = lambda papka: D.chitat_spisok(papka, D.CHERNYJ)


def pisat(papka, imya, *stroki):
    with open(os.path.join(papka, imya), 'w', encoding='utf-8') as f:
        f.write(''.join(s + '\n' for s in stroki))


def chitat(path):
    with open(path, encoding='utf-8') as f:
        return f.read()


r = go(zagruzka_s=10 ** 9)
ok('не поднялась за общий предел 45 мин — сразу в чёрный, с номером заказа, не в карантин', list(cherny(r.m.papka)) == [7] and cherny(r.m.papka)[7][-1] == '501' and not kar(r.m.papka),
   f'{cherny(r.m.papka)} {kar(r.m.papka)}')
r = go(smert_s=700, stoit=True)
ok('обрыв ssh (машина замолчала) — в карантин', list(kar(r.m.papka)) == [7] and not cherny(r.m.papka), f'{kar(r.m.papka)} {cherny(r.m.papka)}')
r = go(stoit=True)
ok('30 мин без хода — в карантин', list(kar(r.m.papka)) == [7] and not cherny(r.m.papka), f'{kar(r.m.papka)} {cherny(r.m.papka)}')
r = go(port_zanyat=True)
ok('занят :8000 (вина образа, не машины) — ни в один список', r.s.get('stopped_by') == 'port_8000_zanyat' and not kar(r.m.papka) and not cherny(r.m.papka), str(kar(r.m.papka)))
r = go(otkaz='not_enough_money')
ok('площадка отказала в заказе — ни в один список', not kar(r.m.papka) and not cherny(r.m.papka), str(kar(r.m.papka)))
r = seriya(po_serveru={7: 10 ** 9}, potolok=0.15)
ok('снята по потолку денег — ни в один список', r.a.popytki[0]['prichina'] == 'potolok_deneg' and not kar(r.papka) and not cherny(r.papka), f'{r.a.popytki} {kar(r.papka)}')
r = seriya(po_serveru={7: 10 ** 9})
pervaya_polnaya = r.a.popytki[0]['usd']
r = seriya(po_serveru={7: 10 ** 9}, potolok=pervaya_polnaya * 0.8)
ok('потолок денег на позднем сроке скачивания (образ не скачан, ≥ половины предела) — в карантин с причиной и заказом, не в чёрный',
   r.a.popytki[0]['prichina'] == 'potolok_deneg' and list(kar(r.papka)) == [7] and not cherny(r.papka) and 'потолку денег' in kar(r.papka)[7][-2] + kar(r.papka)[7][-1], f'{r.a.popytki} {kar(r.papka)}')
r = seriya(po_serveru={7: 10 ** 9}, potolok=pervaya_polnaya * 0.2)
ok('потолок денег в самом начале скачивания — ни в один список (машина ещё ничего не показала)', not kar(r.papka) and not cherny(r.papka), f'{r.a.popytki} {kar(r.papka)}')
def _zaglushka_potolka(**kw):
    """Минимум полей CloreMashina для `_uchest_potolok`: снята по потолку на 40-й мин из 45; `kw` меняет поля."""
    papka = tempfile.mkdtemp(prefix='cd-pot-')
    st = dict(prichina='potolok_deneg', sboy_uchten=False, gotov=False, prikreplen=False, t0=0.0, t1=2400.0, predel_s=2700.0, papka=papka,
              server={'id': 7}, oid=501, diagnoz_tekst=lambda: 'контейнер ни разу не стартовал')
    st.update(kw)
    return types.SimpleNamespace(**st)


for nazvanie, kw in (('образ скачан (gotov)', dict(gotov=True)), ('образ скачан (prikreplen)', dict(prikreplen=True)), ('причина — не потолок', dict(prichina='')), ('сбой уже учтён', dict(sboy_uchten=True))):
    z = _zaglushka_potolka(**kw)
    D.CloreMashina._uchest_potolok(z)
    ok(f'потолок на позднем сроке: {nazvanie} — в списки не пишем', not kar(z.papka) and not cherny(z.papka), f'{kar(z.papka)} {cherny(z.papka)}')
r = seriya(po_serveru={7: 100}, potolok=50.0)
ok('образ скачан, потолок не достигнут — ни в один список', not kar(r.papka) and not cherny(r.papka), f'{kar(r.papka)} {cherny(r.papka)}')
r = po3(po_serveru={7: 100, 8: 10 ** 9, 9: 10 ** 9})
ok('уступившие в группе «по 3» — ни в один список', not kar(r.papka) and not cherny(r.papka), f'{kar(r.papka)} {cherny(r.papka)}')


def propal(do=None):
    """Заказ пропал из my_orders; `do(m, k)` — что случилось перед этим."""
    k = Chasy()
    c = FakeClore(k)
    papka = tempfile.mkdtemp(prefix='cd-')
    m = mashina(c, k, papka)
    m.sozdat()
    if do:
        do(m, k)
    c.orders = [o for o in c.orders if o['id'] == 1]
    for _ in range(3):
        m.shag()
    return m, papka


m, p = propal()
ok('Clore отменил заказ — в карантин', m.prichina == 'zakaza_net' and list(kar(p)) == [7] and not cherny(p), f'{m.prichina} {kar(p)}')
m, p = propal(lambda m, k: D.zapisat_json(m.path, {'snyat': True}))
ok('заказ сняли мы сами (сторож, команда) — машину не виним', m.prichina == 'zakaza_net' and not kar(p) and not cherny(p), str(kar(p)))
m, p = propal(lambda m, k: k.sleep(12 * 3600))
ok('кончилась аренда — машину не виним', m.prichina == 'zakaza_net' and not kar(p) and not cherny(p), str(kar(p)))

print('[6б] выбор: белые, потом чистые; карантин — только без чистых; чёрные никогда')
p = tempfile.mkdtemp(prefix='cd-')
pisat(p, 'karantin-spisok.txt', '1\t13.12 10:00\tмашина замолчала\t11')
pisat(p, 'belyj-spisok.txt', '1\t13.12 10:00\tпроверена')
pisat(p, 'chernyj-spisok.txt', '3\t13.12 10:00\tпо слову директора')
troe = [server(1, cena=5), server(2, cena=20), server(3, cena=1)]
ok('чистая берётся, хоть карантинная дешевле и из белого', [s['id'] for s in D.vybrat_servery(troe, 3, papka=p)] == [2], str([s['id'] for s in D.vybrat_servery(troe, 3, papka=p)]))
ok('чистых нет — из карантина; чёрная не берётся никогда', [s['id'] for s in D.vybrat_servery([troe[0], troe[2]], 3, papka=p)] == [1] and D.vybrat_server([troe[2]], papka=p) is None)
ok('чистая не прошла фильтр (цена выше потолка) — считается, что чистых нет', D.vybrat_server(troe, 0.5, papka=p)['id'] == 1)

print('[6в] переменные отбора (CLORE_VHOD_MIN, CLORE_NE_BRAT, CLORE_BEZ_KARANTINA): не заданы — как раньше; заданы — свой порог входа, чужие машины, без карантина')
_pe = {k: os.environ.pop(k, None) for k in ('CLORE_VHOD_MIN', 'CLORE_NE_BRAT', 'CLORE_BEZ_KARANTINA')}
try:
    p6 = tempfile.mkdtemp(prefix='cd-')
    pisat(p6, 'karantin-spisok.txt', '1\t13.12 10:00\tмашина замолчала\t11')
    sp6 = [server(1, cena=5, down=600), server(2, cena=12, down=329), server(3, cena=15, down=900)]
    bez = lambda **kw: [s['id'] for s in D.vybrat_servery(sp6, 3, papka=p6, **kw)]      # noqa: E731
    ok('без переменных порог образа 330 режет машину со входом 329, карантин (1) — запасной после чистых', bez(vhod_min_mbit=330) == [3] and bez() == [2, 3],
       f'{bez(vhod_min_mbit=330)} {bez()}')
    os.environ['CLORE_VHOD_MIN'] = '100'
    ok('CLORE_VHOD_MIN=100 заменяет порог образа 330: машина со входом 329 проходит', bez(vhod_min_mbit=330) == [2, 3], str(bez(vhod_min_mbit=330)))
    os.environ['CLORE_VHOD_MIN'] = '700'
    ok('CLORE_VHOD_MIN=700 строже общего: остаётся машина со входом 900', bez() == [3], str(bez()))
    del os.environ['CLORE_VHOD_MIN']
    os.environ['CLORE_NE_BRAT'] = '3'
    ok('CLORE_NE_BRAT=3 — машины 3 нет, остальные как раньше', bez() == [2], str(bez()))
    os.environ['CLORE_BEZ_KARANTINA'] = '1'
    ok('CLORE_BEZ_KARANTINA=1 при единственной чистой 2 и чужой 3 — берётся 2, карантинная 1 не берётся', bez() == [2] and
       [s['id'] for s in D.vybrat_servery([sp6[0]], 3, papka=p6)] == [], f'{bez()}')
finally:
    for _k in ('CLORE_VHOD_MIN', 'CLORE_NE_BRAT', 'CLORE_BEZ_KARANTINA'):
        os.environ.pop(_k, None)
    os.environ.update({_k: _v for _k, _v in _pe.items() if _v is not None})

r_kar = tempfile.mkdtemp(prefix='cd-')
kk = Chasy()
odin = FakeClore(kk)                 # один на все серии: номера заказов у настоящего Clore не повторяются
odin.servers = [server(7, cena=10.0)]


def odna(zagruzka_s):
    odin.zagruzka_s, bylo_n = zagruzka_s, len(odin.bodies)
    r = seriya(c=odin, k=kk, papka=r_kar, predel_min=9)
    r.servery = r.servery[bylo_n:]
    return r


r = odna(10 ** 9)
ok('первый сбой — карантин', r.servery == [7] and list(kar(r_kar)) == [7] and not cherny(r_kar), f'{r.servery} {kar(r_kar)}')
r = odna(300)
ok('из карантина взяли (чистых нет), отработала — с 27.12 СНЯТА с карантина (доказала подъём), не в чёрном; причина в snyato-spisok.txt', r.rc == 0 and r.servery == [7] and not kar(r_kar) and not cherny(r_kar)
   and 'из karantin-spisok.txt' in open(os.path.join(r_kar, D.SNYATO), encoding='utf-8').read(), f'{r.rc} {r.servery} {kar(r_kar)}')
kk.t += 1
r = odna(10 ** 9)
ok('после снятия новый сбой — снова «первый»: в карантин, не в чёрный', r.servery == [7] and list(kar(r_kar)) == [7] and not cherny(r_kar), f'{r.servery} {kar(r_kar)} {cherny(r_kar)}')
kk.t += 1
r = odna(10 ** 9)
ok('из карантина сбой снова — сразу в чёрный «повтор после карантина», из карантина убрана', r.servery == [7] and list(cherny(r_kar)) == [7]
   and cherny(r_kar)[7][1].startswith('повтор после карантина: ') and not kar(r_kar), f'{cherny(r_kar)} {kar(r_kar)}')
r = odna(300)
ok('после этого не берётся вовсе', r.servery == [], str(r.servery))

p = tempfile.mkdtemp(prefix='cd-')
kuda = [D.uchest_sboy(p, 5, 'машина замолчала', 100), D.uchest_sboy(p, 5, 'то же самое увидел сторож', 100), D.uchest_sboy(p, 6, 'нет хода 30 мин', 101)]
ok('один заказ дважды (драйвер и сторож) — не повтор', kuda == ['karantin', '', 'karantin'] and list(kar(p)) == [5, 6] and not cherny(p), f'{kuda} {cherny(p)}')
kuda = [D.uchest_sboy(p, 5, 'машина замолчала', 102), D.uchest_sboy(p, 5, 'ещё раз', 103)]
ok('новый заказ — в чёрный, строка карантина убрана, соседняя цела; чёрную дальше не трогаем', kuda == ['chernyj', ''] and list(cherny(p)) == [5] and list(kar(p)) == [6], f'{kuda} {kar(p)}')
kuda = D.uchest_sboy(p, 6, 'не поднялась за 45.0 мин', 101, za_predel=True)
ok('тот же заказ дошёл до общего предела — в чёрный без слова «повтор»', kuda == 'chernyj' and not cherny(p)[6][1].startswith('повтор') and not kar(p), f'{kuda} {cherny(p).get(6)}')

print('[6в] сторож (умер драйвер) пишет по тому же правилу')


def storozh_snyal(st_kw, puls_vozrast_s=10, ofline=False):
    k = Chasy()
    c = FakeClore(k)
    c.create_order({'renting_server': 7})
    if ofline:
        c.orders[-1]['online'] = False
    p = tempfile.mkdtemp(prefix='cd-')
    put = os.path.join(p, 'zakaz-x.json')
    D.zapisat_json(put, {'cena_h': 0.5, 't0': k(), 'zagruzka_max_s': 2700.0, 'order_id': 501, 'server': 7, 'snyat': False, **st_kw})
    D.tronut(put + '.puls')

    def sleep(s):
        k.sleep(s)
        os.utime(put + '.puls', (k() - puls_vozrast_s, k() - puls_vozrast_s))

    sleep(0)
    D.storozh(put, c, clock=k, sleep=sleep)
    return c, p


c, p = storozh_snyal({'zagruzhen': False})
ok('сторож: не развернулась за общий предел — в чёрный', c.cancels == [501] and list(cherny(p)) == [7] and not kar(p), f'{c.cancels} {cherny(p)} {kar(p)}')
c, p = storozh_snyal({'zagruzhen': True, 'derzhat': True}, ofline=True)
ok('сторож: держимая машина не на связи — в карантин', c.cancels == [501] and list(kar(p)) == [7] and not cherny(p), f'{c.cancels} {kar(p)} {cherny(p)}')
c, p = storozh_snyal({'zagruzhen': True}, puls_vozrast_s=700)
ok('сторож: молчит драйвер — машина не виновата', c.cancels == [501] and not kar(p) and not cherny(p), f'{c.cancels} {kar(p)}')

print('[6г] перенос прежнего чёрного списка (проба и запись, в tmp)')
koren = tempfile.mkdtemp(prefix='cd-')
p = os.path.join(koren, 'clore')
os.makedirs(p)
txt = ['# id сервера <TAB> дата <TAB> причина <TAB> заказ',
       '11\t13.12 10:30\tобраз 22 ГБ не развернулся за 15 мин\t2580916, 2580947',
       '12\t13.12 10:52\tпо слову директора\tномер не найден',
       '13\t13.12 13:14\tотменённый заказ (слово владельца TG 2553)\t2581813',
       '14\t14.12 20:14\tобраз не развернулся за 30 мин',
       '15\t17.12 14:59\tне поднялась за 30.0 мин (вход 196 Мбит/с)',
       '16\t18.12 15:15\tне поднялась за 45.0 мин (вход 479 Мбит/с); порт ssh проброшен',
       '17\t20.12 12:00\tобраз не развернулся за 45 мин (снял сторож)',
       '18\t20.12 12:00\tповтор после карантина: машина замолчала\t77',
       '19 13.12 10:00 по слову владельца']
tsv = ['# сервер\tкогда\tпочему', '11\t13.12 10:30\tобраз 22 ГБ не развернулся за 15 мин', '20\t13.12 10:30\tне встал']
pisat(p, 'chernyj-spisok.txt', *txt)
pisat(p, 'chernyj-spisok.tsv', *tsv)
bylo = {f: chitat(os.path.join(p, f)) for f in sorted(os.listdir(p))}
pechat = []
rc = D.perenos(p, False, pechat.append)
ok('проба: всё названо, на диске ничего не изменилось', rc == 0 and 'в чёрном остаётся 5, в карантин 5' in pechat[0] and 'проба' in pechat[-1]
   and {f: chitat(os.path.join(p, f)) for f in sorted(os.listdir(p)) if f != 'vorota.lock'} == bylo and not os.path.exists(os.path.join(koren, '_k-ubore')), '\n'.join(pechat))
rc = D.perenos(p, True, pechat.append)
ok('запись: в чёрном — за 45 мин, по слову и повтор', rc == 0 and sorted(D.CA.chernyj_spisok(p)) == [12, 16, 17, 18, 19], str(sorted(D.CA.chernyj_spisok(p))))
ok('остальные — в карантине с исходной причиной и заказом, включая строку только из .tsv', sorted(kar(p)) == [11, 13, 14, 15, 20]
   and kar(p)[11] == ['13.12 10:30', 'образ 22 ГБ не развернулся за 15 мин', '2580916, 2580947'], str(kar(p)))
arhiv = os.path.join(koren, '_k-ubore')
kopii = {f.split('.do-perenosa')[0]: chitat(os.path.join(arhiv, f)) for f in os.listdir(arhiv)}
ok('прежние файлы целы в _k-ubore, .tsv из папки списков уехал', kopii == bylo and not os.path.exists(os.path.join(p, 'chernyj-spisok.tsv'))
   and chitat(os.path.join(p, 'chernyj-spisok.txt')).startswith(txt[0] + '\n'), str(sorted(kopii)))
posle = (chitat(os.path.join(p, 'chernyj-spisok.txt')), chitat(os.path.join(p, 'karantin-spisok.txt')), sorted(os.listdir(arhiv)))
D.perenos(p, True, pechat.append)
ok('второй запуск ничего не меняет', posle == (chitat(os.path.join(p, 'chernyj-spisok.txt')), chitat(os.path.join(p, 'karantin-spisok.txt')), sorted(os.listdir(arhiv))))
ok('без ключа режима команда ничего не делает', D.main(['perenos']) == 2)
# _k-ubore на другом диске (живой перенос 20.12 упал EXDEV на .tsv после записи чёрного): переименование между дисками — ошибка
koren2 = tempfile.mkdtemp(prefix='cd-')
p2 = os.path.join(koren2, 'clore')
os.makedirs(p2)
pisat(p2, 'chernyj-spisok.txt', *txt)
pisat(p2, 'chernyj-spisok.tsv', *tsv)
import errno as _errno
_rename, _replace = os.rename, os.replace
def _mezhdu_diskami(a, b, *_a, **_k):
    if '_k-ubore' in str(b):
        raise OSError(_errno.EXDEV, 'Invalid cross-device link')
    return _rename(a, b)
os.rename = os.replace = _mezhdu_diskami
try:
    rc2 = D.perenos(p2, True, pechat.append)
finally:
    os.rename, os.replace = _rename, _replace
ok('_k-ubore на другом диске: перенос доходит до конца, .tsv уехал в архив', rc2 == 0 and not os.path.exists(os.path.join(p2, 'chernyj-spisok.tsv'))
   and any(f.startswith('chernyj-spisok.tsv.do-perenosa') for f in os.listdir(os.path.join(koren2, '_k-ubore'))) and sorted(D.CA.chernyj_spisok(p2)) == [12, 16, 17, 18, 19])
D.NASTROJKI = nastrojki_s(chernyj_prichiny={'za_predel': [''], 'po_slovu': ['по слову'], 'povtor': 'повтор: '})
ok('пустая фраза причины (совпала бы со всем) не принимается — действуют прежние', D.nastrojki()['chernyj_prichiny'] == boevye['chernyj_prichiny'])
D.NASTROJKI = BOEVYE_NASTROJKI

# Z87 (26.12, приёмка r5, мутант «ослабить фильтр karantin_spisok»): «только белые» — белая машина из КАРАНТИНА не берётся; без флага карантин — как раньше, лишь когда чистых нет
pb = tempfile.mkdtemp(prefix='cd-')
open(os.path.join(pb, 'belyj-spisok.txt'), 'w', encoding='utf-8').write('# id\tдата\tчем проверен\n3\t13.12 10:00\tпроверена\n4\t13.12 10:00\tпроверена\n')
open(os.path.join(pb, 'karantin-spisok.txt'), 'w', encoding='utf-8').write('# id\tдата\tпричина\n3\t13.12 10:00\tмашина замолчала\t11\n')
s3, s4 = server(3, cena=3), server(4, cena=4)
ids = lambda r: [s['id'] for s in r]  # noqa: E731
ok('только белые: белая из карантина не берётся, чистая белая — да', ids(D.vybrat_servery([s3, s4], 3, papka=pb, tolko_belye=True)) == [4])
ok('только белые: в наличии одна белая, и та в карантине, — машины нет (запасного входа нет)', D.vybrat_servery([s3], 3, papka=pb, tolko_belye=True) == [] and D.vybrat_server([s3], papka=pb, tolko_belye=True) is None)
ok('без флага: чистая есть — карантин не берём; чистых нет — карантин как прежде', ids(D.vybrat_servery([s3, s4], 3, papka=pb, tolko_belye=False)) == [4] and ids(D.vybrat_servery([s3], 3, papka=pb, tolko_belye=False)) == [3])
ok('не белая (id 9) при «только белые» отсеяна, даже дешёвая', D.vybrat_servery([server(9, cena=1)], 3, papka=pb, tolko_belye=True) == [])

print('[Z116] предел «нода не вышла в running» у trellis_trial на Clore = предел заказа + 10 мин, не вшитый час')
_mg75 = D.CloreMG(types.SimpleNamespace(predel_s=75 * 60.0), None)
_mg45 = D.CloreMG(types.SimpleNamespace(predel_s=45 * 60.0), None)
ok('заказ с пределом 75 мин → 5100 с; с 45 мин → не меньше часа', _mg75.predel_do_running_s == 5100.0 and _mg45.predel_do_running_s == 3600.0, f'{_mg75.predel_do_running_s} {_mg45.predel_do_running_s}')
ok('trellis_trial берёт его у площадки (Clore 75 → 5100), Salad без свойства — 3600', T.predel_do_running_s(_mg75) == 5100.0 and T.predel_do_running_s(object()) == 3600.0)

print('ИТОГО: ' + ('всё в норме' if not bad else f'провалов {bad}'))
sys.exit(1 if bad else 0)
