#!/usr/bin/env bash
# Запуск Voice Drop. При сборке deb (build.sh) @LIBDIR@ заменяется на /usr/lib/voice-drop.
# Дополнительные параметры можно положить в ~/.config/voice-drop/args (например: --paste ctrl+v --beep);
# этот файл читает сам voice_drop.py.
LIBDIR="@LIBDIR@"
DATA_HOME="${XDG_DATA_HOME:-$HOME/.local/share}"
VENV="$DATA_HOME/voice-drop/venv"
LOG="${XDG_STATE_HOME:-$HOME/.local/state}/voice-drop.log"
export VOICE_DROP_LOG="$LOG"
mkdir -p "$(dirname "$LOG")"

notify() { command -v notify-send >/dev/null && notify-send -a "Voice Drop" -i voice-drop "Voice Drop" "$1"; }

exec 9>"${XDG_RUNTIME_DIR:-/tmp}/voice-drop.lock"
flock -n 9 || { echo "Voice Drop уже запущен"; exit 0; }

# Первый запуск: venv и модель ставятся в домашний каталог пользователя.
# После обновления пакета (версия в метке не совпадает) окружение достраивается без скачивания модели.
STAMP="$VENV/.voice-drop-ok"
WANT="$(cat "$LIBDIR/VERSION" 2>/dev/null || echo dev)"
SETUP_ARGS=()
if [[ ! -x "$VENV/bin/python" || ! -f "$STAMP" ]]; then
  MSG="Первый запуск: ставлю зависимости и скачиваю модель (~1 ГБ). Это займёт несколько минут."
elif [[ "$(cat "$STAMP")" != "$WANT" ]]; then
  MSG="Обновляю окружение Python до версии $WANT…"
  SETUP_ARGS=(--skip-model --skip-caps)
else
  MSG=""
fi
if [[ -n "$MSG" ]]; then
  if [[ -t 0 && -t 1 ]]; then
    "$LIBDIR/voice-drop-setup" "${SETUP_ARGS[@]}" || exit 1
  else
    notify "$MSG"
    if ! "$LIBDIR/voice-drop-setup" --non-interactive "${SETUP_ARGS[@]}" >>"$LOG" 2>&1; then
      notify "Не удалось подготовить Voice Drop. Подробности: $LOG"
      exit 1
    fi
  fi
fi

if [[ -t 1 ]]; then
  exec "$VENV/bin/python" "$LIBDIR/voice_drop.py" "$@"
else
  exec "$VENV/bin/python" "$LIBDIR/voice_drop.py" "$@" >>"$LOG" 2>&1
fi
