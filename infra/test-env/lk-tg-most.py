#!/usr/bin/env python3
"""Z148 · мост бота кабинета для закрытого стенда (контейнеры стенда без выхода наружу — А4, v3.5 п. 2.1).

Токен бота лежит ТОЛЬКО здесь (файл `LK_MOST_TOKEN_FILE`, 640 root:remlab-test), в контейнер он не попадает.
  входящие:  Telegram `getUpdates` (длинный опрос; вебхук до закрытой сети не дойдёт) → тот же адрес `/api/lk/tg/webhook`, что у прода,
             изнутри контейнера (`stend.sh exec app node …`): секрет вебхука берётся из окружения самого контейнера, сюда он не попадает;
  исходящие: сервер кладёт сообщения строками JSON в `LK_TG_OUTBOX` (`lib/lk/tg-bot.ts`) → мост забирает файл, шлёт `sendMessage`.
Живёт по таймеру (`--minutes`, по умолчанию 240) и сам выходит: круглосуточного опроса докера нет. Текст сообщений (в нём код входа) в журнал не пишется.
Бот с вебхуком (кто-то поставил `setWebhook`) опрос не отдаёт (409) — мост ждёт минуту и пробует снова.
Запуск: службой `remlab-stend-lk-most` (лист `stend-lk-bot-sudo.sh`); руками — `python3 lk-tg-most.py --minutes 5`.
"""
import argparse
import json
import os
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request

API = 'https://api.telegram.org'
OUTBOX = '/app/data/trial/lk-tg-outbox.jsonl'
HOOK_JS = ("let b='';process.stdin.on('data',d=>b+=d).on('end',async()=>{try{const r=await fetch('http://127.0.0.1:3000/api/lk/tg/webhook',"
           "{method:'POST',headers:{'content-type':'application/json','x-telegram-bot-api-secret-token':process.env.LK_TG_WEBHOOK_SECRET||''},body:b});"
           "console.log(r.status)}catch(e){console.log('ERR')}})")
LONG_POLL_S = 25
OUTBOX_EVERY_S = 2.0
CONFLICT_WAIT_S = 60


class TgError(Exception):
    def __init__(self, code: int, text: str):
        super().__init__(f'telegram {code}: {text}')
        self.code, self.text = code, text


def log(msg: str) -> None:
    print(f'{time.strftime("%F %T")} [lk-most] {msg}', flush=True)


def tg_call(token: str, method: str, params: dict, timeout: float) -> object:
    req = urllib.request.Request(f'{API}/bot{token}/{method}', data=json.dumps(params).encode(), headers={'content-type': 'application/json'})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            j = json.load(r)
    except urllib.error.HTTPError as e:
        try:
            j = json.load(e)
        except Exception:  # noqa: BLE001
            j = {}
        raise TgError(e.code, str(j.get('description') or 'http error')[:200]) from None
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise TgError(0, type(e).__name__) from None   # причину без адреса: в нём токен
    if not j.get('ok'):
        raise TgError(int(j.get('error_code') or 0), str(j.get('description') or '')[:200])
    return j.get('result')


def app_exec(argv: list, stdin: str | None = None, timeout: float = 60) -> tuple:
    stend_sh = os.environ.get('STEND_SH', '/opt/remlab-test/infra/test-env/stend.sh')
    p = subprocess.run([stend_sh, 'exec', 'app', *argv], input=stdin, capture_output=True, text=True, timeout=timeout)
    return p.returncode, p.stdout


class Most:
    def __init__(self, token: str, tg=tg_call, run=app_exec):
        self.token, self.tg, self.run = token, tg, run
        self.offset = 0
        self.outbox = OUTBOX

    def vhodyashchie(self, wait_s: int = LONG_POLL_S) -> int:
        """Один круг: забрать обновления, отдать каждое в вебхук сайта; offset сдвигается только после приёма (200) — иначе повтор через круг."""
        ups = self.tg(self.token, 'getUpdates', {'offset': self.offset, 'timeout': wait_s, 'allowed_updates': ['message']}, wait_s + 15) or []
        n = 0
        for u in ups:
            rc, out = self.run(['node', '-e', HOOK_JS], stdin=json.dumps(u))
            if rc != 0 or out.strip() != '200':
                log(f'сайт стенда не принял обновление (rc={rc}, ответ={out.strip()[:20]!r}) — повтор на следующем круге')
                return n
            self.offset = int(u['update_id']) + 1
            n += 1
        return n

    def ischodyashchie(self) -> int:
        """Один круг: забрать файл исходящих, разослать. Временный сбой Telegram — остаток возвращается в файл, постоянный (чат закрыл бота, 400/403) — пропуск."""
        work = self.outbox + '.work'
        rc, out = self.run(['sh', '-c', f'w={work}; f={self.outbox}; if [ -s "$w" ]; then cat "$w"; elif [ -s "$f" ]; then mv "$f" "$w" && cat "$w"; fi'])
        if rc != 0 or not out.strip():
            return 0
        lines = [ln for ln in out.split('\n') if ln.strip()]
        sent = 0
        for i, ln in enumerate(lines):
            try:
                msg = json.loads(ln)
                params = {'chat_id': msg['chat_id'], 'text': msg['text']}
                if msg.get('reply_markup'):
                    params['reply_markup'] = msg['reply_markup']
                if msg.get('parse_mode') == 'HTML':      # код в <code> (Z177-n76): без вида текста человек увидел бы теги
                    params['parse_mode'] = 'HTML'
            except (ValueError, KeyError, TypeError):
                log('битая строка в файле исходящих — пропущена')
                continue
            try:
                self.tg(self.token, 'sendMessage', params, 15)
                sent += 1
            except TgError as e:
                if e.code == 400 and 'url' in json.dumps(params.get('reply_markup', {})):
                    # Telegram не принял кнопку-ссылку (внутренний адрес стенда): код важнее — шлём его без кнопки (Z177-n76)
                    try:
                        url = params.pop('reply_markup')['inline_keyboard'][0][0]['url']
                        params['text'] = params['text'] + '\nСсылка для входа: ' + url + '\nИли введите код на сайте.'
                        self.tg(self.token, 'sendMessage', params, 15)
                        sent += 1
                        log('кнопку-ссылку Telegram не принял — код отправлен без кнопки')
                        continue
                    except TgError as e2:
                        e = e2
                if e.code in (400, 403):
                    log(f'сообщение не доставлено ({e.code}: {e.text}) — пропущено')
                    continue
                log(f'Telegram не ответил ({e.code or e.text}) — остаток ({len(lines) - i}) вернётся в очередь')
                self.run(['sh', '-c', f'cat > {work}'], stdin='\n'.join(lines[i:]) + '\n')
                return sent
        self.run(['sh', '-c', f': > {work}'])
        return sent


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--minutes', type=float, default=240)
    args = ap.parse_args(argv)
    path = os.environ.get('LK_MOST_TOKEN_FILE', '/etc/remlab-lk-most/token')
    try:
        token = open(path, encoding='utf-8').read().strip()
    except OSError:
        log(f'нет файла токена {path}')
        return 2
    if not token:
        log('файл токена пуст')
        return 2
    most = Most(token)
    try:
        me = most.tg(token, 'getMe', {}, 15)
        log(f'бот: @{(me or {}).get("username")}; живу {args.minutes:g} мин')
    except TgError as e:
        log(f'getMe не прошёл ({e.code or e.text})')
        return 3
    stop = threading.Event()
    deadline = time.time() + args.minutes * 60

    def out_loop():
        while not stop.wait(OUTBOX_EVERY_S):
            try:
                most.ischodyashchie()
            except Exception as e:  # noqa: BLE001
                log(f'исходящие: сбой {type(e).__name__}')

    th = threading.Thread(target=out_loop, daemon=True)
    th.start()
    try:
        while time.time() < deadline:
            try:
                most.vhodyashchie()
            except TgError as e:
                if e.code == 409:
                    log('Telegram: у бота стоит вебхук — опрос не отдаётся; жду минуту')
                    stop.wait(CONFLICT_WAIT_S)
                else:
                    log(f'getUpdates: {e.code or e.text}; жду 10 с')
                    stop.wait(10)
            except Exception as e:  # noqa: BLE001
                log(f'входящие: сбой {type(e).__name__}; жду 10 с')
                stop.wait(10)
    finally:
        stop.set()
        th.join(timeout=5)
    log('срок вышел — выхожу')
    return 0


if __name__ == '__main__':
    sys.exit(main())
