#!/usr/bin/env python3
"""Z511: сторож ночного обогащения (enrich_nochi_storozh.py) — три случая лога (норма / ноль обогащено / шаг не запускался),
выключенный рубильник, код возврата CLI. Без базы, сети и платного; alert.sh не вызывается (без --alert)."""
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import remlab_tmp  # noqa: E402
remlab_tmp.use('test_enrich_nochi_storozh')
import enrich_nochi_storozh as S  # noqa: E402

ENR = 'STEPTIME name=enrich start=a end=b sec=%d rc=0 res=ok cpu=8.0'


def _log(*mid, end=True, stop=False):
    out = ['=== 2026-12-30 10:40:01 старт ===', 'STEPTIME name=load3 start=a end=b sec=32 rc=0 res=warn cpu=1.0']
    if stop:
        out += ['WARN:shrink: магазин пропущен', 'загрузка упала — дальше по цепочке не идём']
    out += list(mid)
    return out + (['=== 2026-12-30 18:00:00 готово (фиды ok=9) ==='] if end else [])


def test_norma():
    assert S.analiz(_log('обогащено 172/172 за 141 с; среднее качество 0.79', ENR % 141)) is None


def test_nol_obogasheno():
    a = S.analiz(_log('обогащено 0/177 за 257 с; среднее качество 0.00', ENR % 257))
    assert a[0] == 'malo' and '0 из 177' in a[1] and 'res=ok' in a[1]


def test_shag_ne_zapuskalsya():
    a = S.analiz(_log(stop=True))
    assert a[0] == 'ne_shel' and 'после «load3»' in a[1] and 'магазин пропущен' in a[1] and '1 шагов' in a[1]


def test_porog_doli_i_idushchij_progon():
    assert S.analiz(_log('обогащено 80/177 за 9 с', ENR % 9))[0] == 'malo'        # 45 % < 50 %
    assert S.analiz(_log('обогащено 100/177 за 9 с', ENR % 9)) is None            # 56 %
    assert S.analiz(_log(end=False, stop=True)) is None                           # прогон ещё идёт
    assert S.analiz(['мусор']) is None


def test_rubilnik_vykl_i_cli():
    cfg = json.load(open(os.path.join(os.path.dirname(HERE), 'rules', 'enrich-nochi-storozh.json'), encoding='utf-8'))
    assert cfg['enabled'] is False                                                # в ветке — ВЫКЛ
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, 'refresh.log')
        open(p, 'w', encoding='utf-8').write('\n'.join(_log('обогащено 0/177 за 257 с', ENR % 257)) + '\n')
        run = lambda env: subprocess.run([sys.executable, '-B', os.path.join(os.path.dirname(HERE), 'enrich_nochi_storozh.py'), '--log', p],  # noqa: E731
                                         capture_output=True, text=True, env={**os.environ, **env})
        off = run({'ENRICH_NOCHI_STOROZH': '0'})
        assert off.returncode == 0 and off.stdout == ''                           # выключен — молчит
        on = run({'ENRICH_NOCHI_STOROZH': '1'})
        assert on.returncode == 1 and '0 из 177' in on.stdout                     # включён env — тревога с числами
        open(p, 'w', encoding='utf-8').write('\n'.join(_log('обогащено 172/172 за 1 с', ENR % 1)) + '\n')
        assert run({'ENRICH_NOCHI_STOROZH': '1'}).returncode == 0                 # норма — тишина
        assert run({'ENRICH_NOCHI_STOROZH': '1', 'PATH': os.environ['PATH']}).returncode == 0


def test_selftest():
    assert S.selftest() == 0


if __name__ == '__main__':
    fails = 0
    for n, f in sorted(globals().items()):
        if n.startswith('test_') and callable(f):
            try:
                f()
                print('ok  ', n)
            except AssertionError as e:
                fails += 1
                print('FAIL', n, e)
    sys.exit(1 if fails else 0)
