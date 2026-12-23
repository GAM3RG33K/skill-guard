# Skill Guard for bash 4 or later. Asks before a typed command adds an agent skill without a review.
if [[ $- == *i* && ${BASH_VERSINFO[0]} -ge 4 && -z ${BLE_VERSION-} && -z ${__skill_guard-} ]] &&
  bind -p 2>/dev/null | grep -qF '"\C-m": accept-line'; then
  __skill_guard=1
  __skill_guard_enter() {
    local words=__WORDS__
    [[ ${READLINE_LINE,,} =~ $words ]] || return 0
    printf '%s' "$READLINE_LINE" | __PYTHON__ -I -S -B __TERMINAL__
    # 3 means stop. If the check itself fails, the line still runs.
    if [[ ${PIPESTATUS[1]} -eq 3 ]]; then
      history -s -- "$READLINE_LINE" # The up arrow brings it back.
      READLINE_LINE= READLINE_POINT=0
    fi
  }
  for __skill_guard_map in emacs-standard vi-insert vi-command; do
    bind -m "$__skill_guard_map" -x '"\C-x\C-]": __skill_guard_enter'
    bind -m "$__skill_guard_map" '"\C-x\C-m": accept-line'
    # Enter arrives as C-j when it is pressed while another command still runs.
    bind -m "$__skill_guard_map" '"\C-m": "\C-x\C-]\C-x\C-m"'
    bind -m "$__skill_guard_map" '"\C-j": "\C-x\C-]\C-x\C-m"'
  done
  unset __skill_guard_map
fi
