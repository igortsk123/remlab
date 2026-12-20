"""AD2 · G: откат и изоляция (tools/direktor/ad2/g_otkat.py, T-20261217-ai-director-2 G; kit/MIGRATION.md «Возврат»).
1) Репетиция на подставном срезе: заморозка, дельта, активация до сверки внешнего эффекта отвергнута, восстановление из резерва
   с тем же instance отвергнуто, с новым — проходит; копия оставлена в recovery, теневая база — shadow.
2) Изоляция статически: код AD2 не шлёт в tmux и Telegram, не пушит, не выкладывает, не трогает службы и процессы; srez.sh
   только забирает копии с машины директора (scp источник — удалённый)."""
import os
import re
import sys
from datetime import datetime, timezone

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
sys.path.insert(0, os.path.dirname(__file__))
from test_ad2_svodka import mir  # noqa: E402  (remlab_tmp.use и путь к ad2 — в test_ad2_import)
sys.path.insert(0, os.path.join(ROOT, 'tools', 'direktor', 'ad2'))
import g_otkat as g  # noqa: E402
import nablyudeniya as nab  # noqa: E402

AD2 = os.path.join(ROOT, 'tools', 'direktor', 'ad2')
ZAPRET = ('send-keys', 'paste-buffer', 'load-buffer', 'api.telegram', 'git push', 'deploy.sh', 'crontab', 'kill ',
          'pkill', 'reply(', 'claude -p')


def test_otkat(tmp_path):
    db, dom = mir(tmp_path)
    nab.sobrat(db, datetime(2026, 12, 17, 21, 44, tzinfo=timezone.utc), koren=dom, okna={'algor': [], 'pakardev': []})
    it = g.repeticiya(db, tmp_path / 'otkat')
    assert it['zamorozka']['dostavki'] == {'inflight': 1} and it['delta_sobytiy'] > 0
    assert it['aktivaciya_do_sverki'] == 'unfinished external action'
    assert it['vneshnie_effekty'] == {'confirmed': 1}
    assert it['vosst_schet'] == it['rezerv_schet']
    assert it['vosst_tot_zhe_instance'] in ('handover', 'new instance required') and it['vosst_novyj_instance'] is None
    assert it['pereklyuchena_rezhim'] == 'recovery' and it['tenevaya_rezhim'] == 'shadow'


def ukazaniya_bez_klavish(t):
    """ukazaniya.py: ровно 3 send-keys (C-u, текст -l, Enter) и только в _klavishi, текст которой — из SHABLONY (ukazaniya.tekst);
    _klavishi зовёт только otpravit. Остальной файл проверяется общим запретом (kill, push, Telegram…)."""
    m = re.search(r'\ndef _klavishi\(.*?(?=\ndef )', t, re.S)
    assert m, 'ukazaniya.py: нет _klavishi'
    telo = m[0]
    assert telo.count("'send-keys'") == 4, 'send-keys: C-u, -l текст, Enter и один Enter-повтор — больше ничего'
    assert sorted(re.findall(r"'send-keys', '-t', okno, ([^)]*?), run=run", telo)) == ["'-l', t", "'C-u'", "'Enter'", "'Enter'"]
    ostalnoe = t.replace(telo, '\n')
    assert ostalnoe.count('_klavishi(') == 1 and 't = tekst(shablon, rab, **kw)' in ostalnoe, 'отправка — только шаблона из набора'
    assert "'Up'" not in t and 'paste-buffer' not in t
    return ostalnoe


def test_ad2_ne_deystvuet_po_zhivomu_puti():
    for name in sorted(os.listdir(AD2)):
        if not name.endswith(('.py', '.sh', '.json')):
            continue
        with open(os.path.join(AD2, name), encoding='utf-8') as f:
            t = f.read()
        if name == 'ukazaniya.py':                                  # AD2-5 п. 2: send-keys — только здесь и только в _klavishi
            t = ukazaniya_bez_klavish(t)
        for z in ZAPRET:
            assert z not in t, f'{name}: «{z}» — AD2 в тени не действует по живому пути'
        # systemctl — только чтение (list-timers, status); менять службы AD2 не может
        m = re.search(r'systemctl[^\n]*?\b(start|stop|restart|enable|disable|daemon-reload|kill|mask|reload)\b', t)
        assert not m, f'{name}: «{m and m[0]}» — службы меняет только директор'
    with open(os.path.join(AD2, 'srez.sh'), encoding='utf-8') as f:
        scp = [s for s in f.read().splitlines() if re.search(r'\bscp\b', s) and not s.lstrip().startswith('#')]
    assert scp and all('"$HOST:$1" "$D/' in s for s in scp), scp          # только чтение: с машины в папку среза (20.12 — с именем)
