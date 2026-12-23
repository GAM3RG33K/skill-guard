# Skill Guard for fish. Asks before a typed command adds an agent skill without a review.
if status is-interactive
    function __skill_guard_enter
        set -l line (commandline -b | string collect)
        if string match -qir -- __WORDS__ $line
            echo
            printf '%s' $line | __PYTHON__ -I -S -B __TERMINAL__
            # 3 means stop. If the check itself fails, the line still runs.
            if test $pipestatus[2] -eq 3
                commandline -f repaint
                return
            end
        end
        commandline -f execute
    end
    function __skill_guard_bind --on-event fish_prompt
        functions -e __skill_guard_bind
        # Keep a binding that the user made.
        if not bind --user \r >/dev/null 2>&1
            for key in \r \n # Enter arrives as \n when it is pressed while a command runs.
                bind $key __skill_guard_enter
                bind -M insert $key __skill_guard_enter
            end
        end
    end
end
