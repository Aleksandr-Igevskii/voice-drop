#!/usr/bin/env bash
# Запуск Voice Drop. При сборке deb (build.sh) @LIBDIR@ заменяется на /usr/lib/voice-drop.
# Настройки хранятся в ~/.config/voice-drop/config.yaml (например: paste: ctrl+v, beep: true);
# этот файл читает сам voice_drop.py.
LIBDIR="@LIBDIR@"
DATA_HOME="${XDG_DATA_HOME:-$HOME/.local/share}"
APP_DATA="$DATA_HOME/voice-drop"
PY="$LIBDIR/python/bin/python3"      # Python и библиотеки из пакета
LOG="${XDG_STATE_HOME:-$HOME/.local/state}/voice-drop.log"
export VOICE_DROP_LOG="$LOG"
mkdir -p "$(dirname "$LOG")"

notify() { command -v notify-send >/dev/null && notify-send -a "Voice Drop" -i voice-drop "Voice Drop" "$1"; }

exec 9>"${XDG_RUNTIME_DIR:-/tmp}/voice-drop.lock"
flock -n 9 || { echo "Voice Drop уже запущен"; exit 0; }

# Чужие настройки Python не должны подменять библиотеки из пакета
unset PYTHONHOME PYTHONPATH
export PYTHONNOUSERSITE=1

# До версии 1.8 окружение Python собиралось у каждого пользователя. Теперь оно в пакете,
# старое (около 200 МБ) больше не нужно; его метка означает, что настройка уже пройдена.
STAMP="$APP_DATA/.setup-ok"
OLD_VENV="$APP_DATA/venv"
if [[ -f "$OLD_VENV/.voice-drop-ok" ]]; then
  touch "$STAMP"
  rm -rf "$OLD_VENV"
fi

# Первый запуск: CapsLock и перенос старых настроек. Модель скачает сама программа, с прогрессом в трее.
if [[ ! -f "$STAMP" ]]; then
  if [[ -t 0 && -t 1 ]]; then
    "$LIBDIR/voice-drop-setup" --skip-model || exit 1
  elif ! "$LIBDIR/voice-drop-setup" --non-interactive --skip-model >>"$LOG" 2>&1; then
    notify "Не удалось подготовить Voice Drop. Подробности: $LOG"
    exit 1
  fi
fi

if [[ -t 1 ]]; then
  exec "$PY" "$LIBDIR/voice_drop.py" "$@"
else
  exec "$PY" "$LIBDIR/voice_drop.py" "$@" >>"$LOG" 2>&1
fi
