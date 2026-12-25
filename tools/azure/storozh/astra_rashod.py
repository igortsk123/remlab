"""Z113: учёт расхода запросов к Azure Astra (советник, рабочие, Codex CLI). Режимы: pered (проверка суточного потолка до запроса) | posle <папка-результата> <файл-вопроса>
(строка расхода в журнал). Журнал: rashod-azure.tsv (время, служба, модель, вход, из кэша, выход, долл., вопрос, ответ). День — по Лондону.
Цены — НЕ здесь: одна формула и одна таблица с сторожем (`azure_storozh.cena_zaprosa`, четыре цены Azure: вход, чтение кэша, запись кэша, выход; длинный контекст не учтён).
Круг 1 Astra по Azure, п. 4 (25.12): прежняя копия считала весь вход запроса по длинной ступени 16/60, если он больше 200 тыс. токенов, — но 200 тыс. были суммой за все ходы
Codex, а не одним запросом, и завышала расход почти вдвое (ad2-krug1: 2,37 вместо около 1,4 долл.)."""
import json
import os
import sys
from datetime import datetime
from zoneinfo import ZoneInfo

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import azure_storozh as AZ  # noqa: E402  — рядом, как у сторожа

ZHURNAL = '/home/pakar/remlab-logs/T-20261222-azure/rashod-azure.tsv'
SUTKI = 30.0          # долл. в сутки на службу gpt (владелец TG 5321/5322, 24.12) — как gpt_sutki в порогах
MESYAC = 1000.0       # долл. в месяц на службу gpt — как potolki.gpt в порогах
NA_ZAPROS = 1.0       # запас на один запрос: не начинать, если до потолка меньше
MODEL = 'gpt-6.3-astra'


def seichas():
    return datetime.now(ZoneInfo('Europe/London'))


def _za(prefiks):
    s = 0.0
    try:
        for ln in open(ZHURNAL, encoding='utf-8'):
            c = ln.rstrip('\n').split('\t')
            if len(c) >= 7 and c[0].startswith(prefiks) and c[1] == 'gpt':
                s += float(c[6])
    except FileNotFoundError:
        pass
    return s


def za_segodnya():
    return _za(seichas().strftime('%Y-%m-%d'))


def za_mesyac():
    return _za(seichas().strftime('%Y-%m'))


def pered():
    s = za_segodnya()
    m = za_mesyac()
    print(f'расход gpt за сегодня (по Лондону): {s:.2f} из {SUTKI:.0f} долл.; за месяц {m:.2f} из {MESYAC:.0f}')
    if s + NA_ZAPROS > SUTKI:
        print(f'СТОП: до суточного потолка {SUTKI:.0f} осталось меньше {NA_ZAPROS:.0f} долл. — запрос не делаю')
        return 1
    if m + NA_ZAPROS > MESYAC:
        print(f'СТОП: до месячного потолка {MESYAC:.0f} осталось меньше {NA_ZAPROS:.0f} долл. — запрос не делаю')
        return 1
    return 0


def tokeny_papki(papka):
    """Сумма токенов всех ходов Codex в папке результата: (вход всего, из кэша, выход)."""
    vh = ch = vy = 0
    try:
        for ln in open(os.path.join(papka, 'sobytiya.jsonl'), encoding='utf-8'):
            try:
                x = json.loads(ln)
            except ValueError:
                continue
            if x.get('type') == 'turn.completed':
                u = x.get('usage', {})
                vh += u.get('input_tokens', 0)
                ch += u.get('cached_input_tokens', 0)
                vy += u.get('output_tokens', 0)
    except FileNotFoundError:
        pass
    return vh, ch, vy


def posle(papka, vopros):
    vh, ch, vy = tokeny_papki(papka)
    doll = AZ.cena_zaprosa(MODEL, vh, ch, vy)
    ok = os.path.isfile(os.path.join(papka, 'otvet.md')) and os.path.getsize(os.path.join(papka, 'otvet.md')) > 0
    st = f'{seichas().strftime("%Y-%m-%d %H:%M")}\tgpt\t{MODEL}\t{vh}\t{ch}\t{vy}\t{doll:.4f}\t{vopros}\t{papka}/otvet.md' + ('' if ok else '\t(ответа нет)')
    with open(ZHURNAL, 'a', encoding='utf-8') as f:
        f.write(st + '\n')
    print(f'расход: вход {vh} (из кэша {ch}), выход {vy}, около {doll:.3f} долл.; за сегодня {za_segodnya():.2f} из {SUTKI:.0f}')
    return 0


if __name__ == '__main__':
    if sys.argv[1:2] == ['pered']:
        sys.exit(pered())
    if sys.argv[1:2] == ['posle'] and len(sys.argv) >= 4:
        sys.exit(posle(sys.argv[2], sys.argv[3]))
    sys.exit('режимы: pered | posle <папка> <файл-вопроса>')
