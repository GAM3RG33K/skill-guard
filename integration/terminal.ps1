# Skill Guard for PowerShell. Asks before a typed command adds an agent skill without a review.
if ($Host.Name -eq 'ConsoleHost' -and (Get-Command Set-PSReadLineKeyHandler -ErrorAction SilentlyContinue)) {
    $skillGuardEnter = Get-PSReadLineKeyHandler | Where-Object { $_.Key -eq 'Enter' } | Select-Object -First 1
    # Keep a binding that the user made.
    if ($skillGuardEnter -and $skillGuardEnter.Function -eq 'AcceptLine') {
        Set-PSReadLineKeyHandler -Key Enter -BriefDescription 'SkillGuard' -ScriptBlock {
            $line = $null
            $cursor = $null
            [Microsoft.PowerShell.PSConsoleReadLine]::GetBufferState([ref]$line, [ref]$cursor)
            if ($line -match __WORDS__) {
                $before = $global:LASTEXITCODE
                [Console]::WriteLine()
                $line | & __PYTHON__ -I -S -B __TERMINAL__
                # 3 means stop. If the check itself fails, the line still runs.
                $stop = $global:LASTEXITCODE -eq 3
                $global:LASTEXITCODE = $before
                if ($stop) {
                    [Microsoft.PowerShell.PSConsoleReadLine]::InvokePrompt()
                    return
                }
            }
            [Microsoft.PowerShell.PSConsoleReadLine]::AcceptLine()
        }
    }
    Remove-Variable skillGuardEnter
}
