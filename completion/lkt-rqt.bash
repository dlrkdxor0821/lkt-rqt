# lkt-rqt bash 자동완성 — rqt_home/default/ 의 프리셋 보완.
#   사용: ~/.bashrc 에 아래 한 줄 추가 후 새 터미널
#     source /home/bds0619/leekt/personal_repo/lkt-rqt/completion/lkt-rqt.bash
_lkt_rqt() {
  local cur; cur="${COMP_WORDS[COMP_CWORD]}"
  local cmd bin home
  cmd="${COMP_WORDS[0]}"
  bin="$(command -v "$cmd" 2>/dev/null || echo "$cmd")"
  bin="$(readlink -f "$bin" 2>/dev/null || echo "$bin")"
  home="$(dirname "$bin")/rqt_home/default"
  if [ "$COMP_CWORD" -eq 1 ]; then
    local presets=""
    local f
    for f in "$home"/*; do
      [ -f "$f" ] && [ -x "$f" ] || continue
      [ "$(basename "$f")" = "anchor_tune_gui.py" ] && continue
      presets+="$(basename "$f") "
    done
    # shellcheck disable=SC2207
    COMPREPLY=( $(compgen -W "$presets --net-only" -- "$cur") )
  fi
}
complete -F _lkt_rqt lkt-rqt ./lkt-rqt
