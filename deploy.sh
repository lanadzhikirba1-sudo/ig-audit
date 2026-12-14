#!/bin/sh
# Выкатка ig-audit на Fly. Не выкатывает, пока идут проверки: рестарт их
# не теряет (data/_jobs.json), но шаг, на котором оборвало, оплачивается
# заново. --force — выкатить всё равно.
set -e
export PATH="$HOME/.fly/bin:$PATH"
cd "$(dirname "$0")"
if [ "$1" != "--force" ]; then
  busy=$(curl -fsS --max-time 10 https://ig-audit-ava.fly.dev/busy \
         | python3 -c 'import json,sys; print(json.load(sys.stdin)["busy"])' 2>/dev/null || echo "?")
  if [ "$busy" = "?" ]; then
    echo "Не узнать очередь (старая версия без /busy или сервис лежит). ./deploy.sh --force, если уверена."
    exit 1
  fi
  if [ "$busy" != "0" ]; then
    echo "Идут проверки: $busy. Подожди или ./deploy.sh --force."
    exit 1
  fi
fi
flyctl deploy --app ig-audit-ava --remote-only
