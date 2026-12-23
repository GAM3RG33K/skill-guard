# Skill Guard for zsh. Asks before a typed command adds an agent skill without a review.
if [[ -o interactive && -o zle && -z ${widgets[skill-guard-accept]-} ]]; then
  zle -A accept-line skill-guard-accept # Keep what Enter did before.
  skill-guard-enter() {
    emulate -L zsh
    local line="$PREBUFFER$BUFFER" words=__WORDS__
    if [[ ${line:l} =~ $words ]]; then
      zle -I
      print -rn -- "$line" | __PYTHON__ -I -S -B __TERMINAL__
      # 3 means stop. If the check itself fails, the line still runs.
      (( pipestatus[2] == 3 )) && return 0
    fi
    zle skill-guard-accept
  }
  zle -N accept-line skill-guard-enter
fi
