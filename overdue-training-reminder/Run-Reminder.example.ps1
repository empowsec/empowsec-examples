<#
    Example wrapper for a scheduled task: reads the secrets from a SecretManagement vault, then runs
    the reminder. Copy it, adjust the names, and schedule this file instead of putting secrets into
    the task's command line.

        Install-Module Microsoft.PowerShell.SecretManagement, Microsoft.PowerShell.SecretStore -Scope CurrentUser
        Register-SecretVault -Name EmpowSec -ModuleName Microsoft.PowerShell.SecretStore
        Set-Secret -Vault EmpowSec -Name EmpowSecApiKey          # csk_..., scope users:read
        Set-Secret -Vault EmpowSec -Name GraphClientSecret

    Copyright (c) 2026 EmpowSec Corporation. MIT License.
#>
[CmdletBinding(SupportsShouldProcess = $true)]
param()

$env:EMPOWSEC_API_KEY = Get-Secret -Vault EmpowSec -Name EmpowSecApiKey -AsPlainText
$env:GRAPH_CLIENT_SECRET = Get-Secret -Vault EmpowSec -Name GraphClientSecret -AsPlainText
$env:GRAPH_TENANT_ID = '00000000-0000-0000-0000-000000000000'
$env:GRAPH_CLIENT_ID = '00000000-0000-0000-0000-000000000000'

try {
    & (Join-Path $PSScriptRoot 'Send-OverdueTrainingReminder.ps1') `
        -From 'security-awareness@example.com' `
        -FallbackRecipient 'it-security@example.com' `
        -MinDaysOverdue 3 `
        -WhatIf:$WhatIfPreference |
        Format-Table -AutoSize |
        Out-String |
        Add-Content -Path (Join-Path $PSScriptRoot 'reminder.log')
}
finally {
    Remove-Item Env:EMPOWSEC_API_KEY, Env:GRAPH_CLIENT_SECRET -ErrorAction SilentlyContinue
}
