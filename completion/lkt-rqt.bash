# lkt-rqt bash 자동완성 (lkt-rviz 와 동일 구조)
#   1번째 인자(SET): rqt_home/ 아래 폴더 이름
#   2번째 인자(PRESET): 그 SET 폴더의 실행 파일 이름
#
# 사용: ~/.bashrc 에 아래 한 줄 추가 후 새 터미널
#   source /home/bds0619/leekt/personal_repo/lkt-rqt/completion/lkt-rqt.bash

_lkt_rqt() {
  local cur; cur="${COMP_WORDS[COMP_CWORD]}"

  # 커맨드 실제 경로 → rqt_home 위치 추정
  local cmd bin home
  cmd="${COMP_WORDS[0]}"
  bin="$(command -v "$cmd" 2>/dev/null || echo "$cmd")"
  bin="$(readlink -f "$bin" 2>/dev/null || echo "$bin")"
  home="$(dirname "$bin")/rqt_home"

  # -p 가 1번째면 SET/PRESET 위치가 한 칸 밀린다
  local off=0
  [ "${COMP_WORDS[1]:-}" = "-p" ] && off=1
  local setpos=$((1 + off)) presetpos=$((2 + off))

  _lkt_sets() { local d b; for d in "$home"/*/; do [ -d "$d" ] || continue; b="$(basename "$d")"; case "$b" in .generated|__pycache__) continue;; esac; printf '%s ' "$b"; done; }
  _lkt_presets() { local f; for f in "$home/$1"/*; do [ -f "$f" ] && [ -x "$f" ] || continue; [ "$(basename "$f")" = "anchor_tune_gui.py" ] && continue; printf '%s ' "$(basename "$f")"; done; }

  if [[ "$cur" == -p?* && "$COMP_CWORD" -eq 1 ]]; then
    mapfile -t COMPREPLY < <(compgen -P '-p' -W "$(_lkt_sets)" -- "${cur#-p}")
  elif [[ "${COMP_WORDS[1]:-}" == -p?* && "$COMP_CWORD" -eq 2 ]]; then
    mapfile -t COMPREPLY < <(compgen -W "$(_lkt_presets "${COMP_WORDS[1]#-p}")" -- "$cur")
  elif [ "$COMP_CWORD" -eq 1 ] && [ "$off" -eq 0 ]; then
    # shellcheck disable=SC2207
    COMPREPLY=( $(compgen -W "-p --net-only $(_lkt_sets) $(_lkt_presets default)" -- "$cur") )
  elif [ "$COMP_CWORD" -eq "$setpos" ]; then
    # shellcheck disable=SC2207
    COMPREPLY=( $(compgen -W "$(_lkt_sets)" -- "$cur") )
  elif [ "$COMP_CWORD" -eq "$presetpos" ]; then
    # shellcheck disable=SC2207
    COMPREPLY=( $(compgen -W "$(_lkt_presets "${COMP_WORDS[$setpos]}")" -- "$cur") )
  fi
}
complete -F _lkt_rqt lkt-rqt ./lkt-rqt
