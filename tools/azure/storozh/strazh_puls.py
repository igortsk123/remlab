#!/usr/bin/env python3
"""К6 (совет 25.12): внешний страж пульса сторожа Azure и его бота.

Сторож денег и бот @RemLab_Azure_bot молчат, пока всё хорошо, — поэтому тишина от них выглядит как «всё в порядке», даже если сторож умер.
Этот скрипт живёт ВНЕ сторожа (таймер пользователя pakar, раз в 5 минут), читает только пульс `/run/remlab-guard/heartbeat` (читается всем) и
`systemctl is-active remlab-guard-bot`, и пишет владельцу ботом remlab — тем же способом, что страж лимита (`claude-strazh-limita`).

Что пишет (всё остальное — тишина):
  • нет пульса дольше 10 минут (файла нет или `ts` старше) — одно сообщение, повтор не чаще раза в 6 часов, пока не починится;
  • служба бота `remlab-guard-bot` не active дольше 10 минут — то же;
  • тревога К1–К5 лежит недоставленной дольше 10 минут (сторож пишет в пульс `outbox_zhdet_min` — возраст самой старой тревоги, которую бот ещё не отправил) — то же;
  • починилось после такого сообщения — «✅ снова работает» (одно).
Ни ключей, ни тел ответов Azure в нём нет: читаются два поля (`ts`, `rezhim`), токен бота читается из `.env` канала и нигде не печатается.

  strazh_puls.py [--proba]    # --proba: ничего не отправляет, печатает, что сделал бы
"""
import argparse
import json
import os
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone

VLADELEC = 95903801
PULS = '/run/remlab-guard/heartbeat'
BOT_UNIT = 'remlab-guard-bot'
STAROST_S = 10 * 60                         # пульс старше — сторож не работает
POVTOR_S = 6 * 3600                         # повторять сообщение, пока не починено
SOST = os.path.expanduser('~/.local/state/azure-strazh-puls.json')
KANAL_ENV = os.path.expanduser('~/.claude/channels/tg-remlab/.env')


def chitat_puls(put=PULS, sejchas=None):
    """(возраст в секундах | None, режим | None). Нет файла, не JSON или нет ts — (None, None)."""
    sejchas = sejchas if sejchas is not None else time.time()
    try:
        with open(put, encoding='utf-8') as f:
            d = json.loads(f.read(8192))
        ts = datetime.fromisoformat(d['ts'])
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)
        return max(0, int(sejchas - ts.timestamp())), d.get('rezhim')
    except (OSError, ValueError, KeyError, TypeError):
        return None, None


def chitat_dostavku(put=PULS):
    """Сколько минут самая старая тревога сторожа лежит недоставленной (поле пульса `outbox_zhdet_min`); нет поля, нечего ждать или пульс не читается — None."""
    try:
        with open(put, encoding='utf-8') as f:
            v = json.loads(f.read(8192)).get('outbox_zhdet_min')
    except (OSError, ValueError, AttributeError):
        return None
    return v if isinstance(v, int) and not isinstance(v, bool) and v >= 0 else None


def bot_aktiven(unit=BOT_UNIT):
    try:
        return subprocess.run(['systemctl', 'is-active', '--quiet', unit], timeout=15).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def reshit(sost, sejchas, vozrast, bot_ok, zhdet=None):
    """Чистая логика: (новое состояние, [тексты]). sost: {'bad': {'puls': ts_nachala, 'bot': ts_nachala}, 'govorili': {'puls': ts, 'bot': ts}}."""
    bad, govorili = dict(sost.get('bad') or {}), dict(sost.get('govorili') or {})
    problemy = {'puls': vozrast is None or vozrast > STAROST_S, 'bot': not bot_ok, 'dostavka': zhdet is not None and zhdet * 60 >= STAROST_S}
    nadpis = {'puls': 'Сторож денег Azure не даёт пульс', 'bot': 'Бот @RemLab_Azure_bot не работает', 'dostavka': 'Тревога сторожа не дошла до вас'}
    out = []
    for k, plokho in problemy.items():
        if plokho:
            nachalo = bad.setdefault(k, sejchas)
            kak_dolgo = sejchas - nachalo
            if k == 'puls' and vozrast is not None:
                kak_dolgo = max(kak_dolgo, vozrast)              # пульс уже был старым к моменту первого взгляда
            if k == 'dostavka' and zhdet is not None:
                kak_dolgo = max(kak_dolgo, zhdet * 60)           # тревога уже лежала к моменту первого взгляда
            if kak_dolgo >= STAROST_S and sejchas - govorili.get(k, 0) >= POVTOR_S:
                minut = max(1, int(kak_dolgo // 60))
                out.append(f'❗ {nadpis[k]} уже {minut} мин: бот её не отправил. Откройте @RemLab_Azure_bot — там кнопка «Состояние». Чинит директор.' if k == 'dostavka'
                           else f'❗ {nadpis[k]} уже {minut} мин. Пока этого нет, деньги Azure никто не стережёт. Чинит директор.')
                govorili[k] = sejchas
        else:
            if bad.pop(k, None) is not None and k in govorili:
                out.append('✅ Тревоги сторожа снова доходят.' if k == 'dostavka'
                           else f'✅ {nadpis[k].replace("не даёт", "снова даёт").replace("не работает", "снова работает")}.')
                govorili.pop(k, None)
            bad.pop(k, None)
    return {'bad': bad, 'govorili': govorili}, out


def token(env=KANAL_ENV):
    try:
        for s in open(env, encoding='utf-8'):
            if s.startswith('TELEGRAM_BOT_TOKEN='):
                return s.split('=', 1)[1].strip().strip('"')
    except OSError:
        pass
    return ''


def otpravit(tekst, tok):
    if not tok:
        return False
    try:
        d = urllib.parse.urlencode({'chat_id': VLADELEC, 'text': tekst}).encode()
        with urllib.request.urlopen(f'https://api.telegram.org/bot{tok}/sendMessage', d, timeout=20) as r:
            return json.load(r).get('ok') is True
    except Exception:  # noqa: BLE001  — сеть/Telegram: в следующий раз
        return False


def main(argv=None, sejchas=None, bot_ok=None, otpr=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--proba', action='store_true')
    ap.add_argument('--sost', default=SOST)
    ap.add_argument('--puls', default=PULS)
    x = ap.parse_args(argv)
    sejchas = sejchas if sejchas is not None else time.time()
    try:
        sost = json.load(open(x.sost, encoding='utf-8'))
    except (OSError, ValueError):
        sost = {}
    vozrast, rezhim = chitat_puls(x.puls, sejchas)
    bot_ok = bot_aktiven() if bot_ok is None else bot_ok
    novoe, texty = reshit(sost, sejchas, vozrast, bot_ok, chitat_dostavku(x.puls))
    for t in texty:
        if x.proba:
            print('ПРОБА: владельцу написал бы:', t)
        elif not (otpr or (lambda s: otpravit(s, token())))(t):
            # не ушло — не запоминаем, что говорили (повтор в следующий раз)
            for k in ('puls', 'bot', 'dostavka'):
                if novoe['govorili'].get(k) == sejchas:
                    novoe['govorili'].pop(k)
    print(f'пульс: {"нет" if vozrast is None else str(vozrast) + " с"}, режим {rezhim}; бот: {"да" if bot_ok else "нет"}; '
          f'тревога ждёт: {chitat_dostavku(x.puls) if chitat_dostavku(x.puls) is not None else "нет"}; сообщений: {len(texty)}')
    if not x.proba:
        os.makedirs(os.path.dirname(x.sost), exist_ok=True)
        tmp = x.sost + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(novoe, f)
        os.replace(tmp, x.sost)
    return 0


if __name__ == '__main__':
    sys.exit(main())
