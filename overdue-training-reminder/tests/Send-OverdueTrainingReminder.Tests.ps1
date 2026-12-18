<#
    Offline tests for Send-OverdueTrainingReminder.ps1. No test framework needed: runs in Windows
    PowerShell 5.1 and PowerShell 7. HTTP is answered by a fake Invoke-HttpJson; the EmpowSec answers
    follow the examples of spec/empowsec-api.yaml.

        powershell -NoProfile -File tests/Send-OverdueTrainingReminder.Tests.ps1
        pwsh -NoProfile -File tests/Send-OverdueTrainingReminder.Tests.ps1

    Copyright (c) 2026 EmpowSec Corporation. MIT License.
#>
$ErrorActionPreference = 'Stop'
. (Join-Path (Split-Path -Parent $PSScriptRoot) 'Send-OverdueTrainingReminder.ps1')
$script:RealInvokeHttpJson = ${function:Invoke-HttpJson}

$script:Passed = 0
$script:Failed = 0

function Test-Case {
    param([string] $Name, [scriptblock] $Body)
    Reset-Fake
    try {
        & $Body
        $script:Passed++
        Write-Host "[pass] $Name"
    }
    catch {
        $script:Failed++
        Write-Host "[FAIL] $Name : $($_.Exception.Message)" -ForegroundColor Red
    }
}

function Assert-Equal {
    param($Expected, $Actual, [string] $What)
    if ($Expected -ne $Actual) { throw "$What : expected <$Expected>, got <$Actual>" }
}

function Assert-True {
    param([bool] $Condition, [string] $What)
    if (-not $Condition) { throw $What }
}

# Fake HTTP

$script:BaseUrl = 'https://api.empowsec.test'
$env:EMPOWSEC_BASE_URL = $script:BaseUrl
$script:EmpowSecBaseUrl = $script:BaseUrl

function New-Answer {
    param([int] $Status, $Body, $RetryAfter = $null)
    $content = ''
    if ($null -ne $Body) { $content = $Body | ConvertTo-Json -Depth 10 }
    [pscustomobject]@{ StatusCode = $Status; Content = $content; RetryAfter = $RetryAfter }
}

function User {
    param([int] $Id, [string] $Name, [string] $Email)
    @{ id = $Id; name = $Name; email = $Email; is_active = $true; role = 'End User'; job_title = 'Analyst'; department = 'Finance'; office_location = 'Berlin'; created_at = '2026-11-29T10:00:00+00:00' }
}

function Training {
    param([int] $UserId, [object[]] $Assignments)
    $overdue = @($Assignments | Where-Object { $_.is_overdue }).Count
    @{ data = @{ user_id = $UserId; summary = @{ total_assignments = $Assignments.Count; completed = 0; in_progress = 0; overdue = $overdue; completion_rate = 0.0 }; assignments = $Assignments } }
}

function Assignment {
    param([string] $Title, [string] $DueAt, [bool] $Overdue)
    @{ id = 1; course = @{ id = 12; title = $Title; category = 'phishing' }; status = 'assigned'; trigger_type = 'manual'; due_at = $DueAt; completed_at = $null; is_overdue = $Overdue; is_escalated = $false; escalated_at = $null; progress = @(); quiz_attempts = @(); best_score = $null; attempt_count = 0; created_at = '2026-11-01T10:00:00+00:00' }
}

function Reset-Fake {
    $script:Requests = New-Object System.Collections.Generic.List[object]
    $script:Sleeps = New-Object System.Collections.Generic.List[object]
    $script:Queue = @{}
    $script:EmpowSecToken = $null
    $script:GraphToken = $null
    $env:EMPOWSEC_API_KEY = 'csk_test_EXAMPLEcompanyKEY0000000000000000'
    $env:GRAPH_TENANT_ID = '00000000-0000-0000-0000-000000000000'
    $env:GRAPH_CLIENT_ID = '11111111-1111-1111-1111-111111111111'
    $env:GRAPH_CLIENT_SECRET = 'test-graph-secret'
    $script:Routes = [ordered]@{
        'GET /api/v1/company/users?'                  = { New-Answer 200 @{ data = @((User 42 'Jane Example' 'jane@example.com'), (User 43 'John Example' 'john@example.com'), (User 44 'Joan <Example>' 'joan@example.com')); meta = @{ current_page = 1; last_page = 1; per_page = 100; total = 3 } } }
        'GET /api/v1/company/users/42/training'       = { New-Answer 200 (Training 42 @((Assignment 'Phishing Fundamentals' '2026-12-01T23:59:59+00:00' $true), (Assignment 'Password Hygiene' '2026-12-15T23:59:59+00:00' $true), (Assignment 'Done Course' '2026-11-01T00:00:00+00:00' $false))) }
        'GET /api/v1/company/users/43/training'       = { New-Answer 200 (Training 43 @((Assignment 'Phishing Fundamentals' '2027-01-15T23:59:59+00:00' $false))) }
        'GET /api/v1/company/users/44/training'       = { New-Answer 200 (Training 44 @((Assignment 'MFA Basics' '2026-12-10T00:00:00+00:00' $true))) }
        'POST /00000000-0000-0000-0000-000000000000/oauth2/v2.0/token' = { New-Answer 200 @{ access_token = 'graph-token'; token_type = 'Bearer'; expires_in = 3599 } }
        'GET /v1.0/users?'                            = {
            param($Uri)
            if ($Uri -like '*jane%40example.com*') { return New-Answer 200 @{ value = @(@{ id = 'a'; mail = 'jane@example.com'; manager = @{ displayName = 'Mary Manager'; mail = 'mary.manager@example.com' } }) } }
            New-Answer 200 @{ value = @(@{ id = 'b'; mail = 'joan@example.com' }) }
        }
        'POST /v1.0/users/security-awareness%40example.com/sendMail' = { New-Answer 202 $null }
    }
}

function Invoke-HttpJson {
    param([string] $Method, [string] $Uri, [hashtable] $Headers = @{}, [string] $Body, [string] $ContentType = 'application/json')
    $parsed = [uri] $Uri
    $script:Requests.Add([pscustomobject]@{ Method = $Method; Uri = $Uri; Headers = $Headers; Body = $Body })
    $key = "$Method $($parsed.AbsolutePath)"
    if ($parsed.Query) { $key += '?' }
    if ($script:Queue.ContainsKey($key) -and $script:Queue[$key].Count -gt 0) {
        $next = $script:Queue[$key][0]
        $script:Queue[$key] = @($script:Queue[$key] | Select-Object -Skip 1)
        return $next
    }
    if (-not $script:Routes.Contains($key)) { throw "unexpected request: $key" }
    & $script:Routes[$key] $Uri
}

function Start-Sleep {
    param([int] $Seconds, [int] $Milliseconds)
    $script:Sleeps.Add([pscustomobject]@{ Seconds = $Seconds; Milliseconds = $Milliseconds })
}

function Get-Requests {
    param([string] $Like)
    @($script:Requests | Where-Object { "$($_.Method) $($_.Uri)" -like $Like })
}

$now = [datetime]::new(2026, 12, 18, 12, 0, 0, [DateTimeKind]::Utc)

Test-Case 'lists overdue assignments of active members only' {
    $items = @(Get-OverdueTraining -DelayMilliseconds 0 -Now $now)
    Assert-Equal 3 $items.Count 'overdue assignments'
    Assert-Equal 'Phishing Fundamentals' $items[0].Course 'first course'
    Assert-Equal 16 $items[0].DaysOverdue 'days overdue'
    Assert-Equal 'jane@example.com' $items[0].Email 'email'
    $list = @(Get-Requests 'GET */api/v1/company/users[?]*')
    Assert-Equal 1 $list.Count 'list requests'
    Assert-True ($list[0].Uri -like '*active=true*' -and $list[0].Uri -like '*per_page=100*') 'list query'
    Assert-Equal 'Bearer csk_test_EXAMPLEcompanyKEY0000000000000000' $list[0].Headers.Authorization 'auth header'
}

Test-Case 'MinDaysOverdue and Department filter' {
    $items = @(Get-OverdueTraining -DelayMilliseconds 0 -Now $now -MinDaysOverdue 5 -Department 'Finance')
    Assert-Equal 2 $items.Count 'assignments at least 5 days overdue'
    Assert-True (@(Get-Requests 'GET */api/v1/company/users[?]*')[0].Uri -like '*department=Finance*') 'department query'
}

Test-Case 'paces requests to stay under the rate limit' {
    $null = Get-OverdueTraining -DelayMilliseconds 1100 -Now $now
    Assert-Equal 3 @($script:Sleeps | Where-Object { $_.Milliseconds -eq 1100 }).Count 'pauses'
}

Test-Case 'retries 429 after Retry-After and 5xx with backoff' {
    $script:Queue['GET /api/v1/company/users?'] = @((New-Answer 429 @{ error = @{ code = 'TOO_MANY_REQUESTS'; message = 'Too many requests.' } } '7'), (New-Answer 503 $null))
    $null = Get-OverdueTraining -DelayMilliseconds 0 -Now $now
    Assert-Equal 3 @(Get-Requests 'GET */api/v1/company/users[?]*').Count 'attempts'
    Assert-Equal 7 $script:Sleeps[0].Seconds 'Retry-After wait'
    Assert-Equal 2 $script:Sleeps[1].Seconds 'backoff wait'
}

Test-Case 'API errors name status and code, never the key' {
    $script:Queue['GET /api/v1/company/users?'] = @(New-Answer 403 @{ error = @{ code = 'FORBIDDEN'; message = 'Missing required scope: users:read' } })
    $message = ''
    try { $null = Get-OverdueTraining -DelayMilliseconds 0 } catch { $message = $_.Exception.Message }
    Assert-True ($message -like '*HTTP 403*FORBIDDEN: Missing required scope: users:read*') "message: $message"
    Assert-True ($message -notlike '*csk_test*') 'no key in the message'
}

Test-Case 'OAuth client credentials when no API key is set' {
    $env:EMPOWSEC_API_KEY = $null
    $env:EMPOWSEC_CLIENT_ID = 'client-id'
    $env:EMPOWSEC_CLIENT_SECRET = 'client-secret'
    $script:Routes['POST /api/v1/company/oauth/token'] = { New-Answer 200 @{ access_token = 'cst_EXAMPLE'; token_type = 'Bearer'; expires_in = 86400 } }
    try {
        $null = Get-OverdueTraining -DelayMilliseconds 0 -Now $now
        $token = @(Get-Requests 'POST */api/v1/company/oauth/token')
        Assert-Equal 1 $token.Count 'one token request'
        Assert-Equal 'client_credentials' ($token[0].Body | ConvertFrom-Json).grant_type 'grant type'
        Assert-Equal 'Bearer cst_EXAMPLE' @(Get-Requests 'GET */users/42/training')[0].Headers.Authorization 'token used'
    }
    finally {
        $env:EMPOWSEC_CLIENT_ID = $null
        $env:EMPOWSEC_CLIENT_SECRET = $null
    }
}

Test-Case 'finds the manager in Entra ID' {
    $manager = Get-EntraManager -Email 'jane@example.com'
    Assert-Equal 'mary.manager@example.com' $manager.Email 'manager'
    Assert-Equal $null (Get-EntraManager -Email 'joan@example.com') 'no manager'
    Assert-Equal 1 @(Get-Requests 'POST *oauth2/v2.0/token').Count 'one Graph token request'
    Assert-True (@(Get-Requests 'GET *graph.microsoft.com*')[0].Uri -like '*expand=manager*') 'expand manager'
}

Test-Case '-WhatIf sends nothing and reports the plan' {
    $plan = @(Invoke-OverdueTrainingReminder -From 'security-awareness@example.com' -DelayMilliseconds 0 -WhatIf)
    Assert-Equal 0 @(Get-Requests 'POST *sendMail').Count 'mails sent'
    Assert-Equal 2 $plan.Count 'recipients'
    $mary = $plan | Where-Object { $_.Recipient -eq 'mary.manager@example.com' }
    Assert-Equal 2 $mary.Assignments 'assignments for Mary'
    Assert-Equal $false $mary.Sent 'not sent'
    $orphans = $plan | Where-Object { $_.Recipient -eq '(no manager)' }
    Assert-Equal 'Joan <Example>' $orphans.Names 'people without a manager'
}

Test-Case 'sends one mail per manager, fallback for the rest, names HTML-encoded' {
    $result = @(Invoke-OverdueTrainingReminder -From 'security-awareness@example.com' -FallbackRecipient 'it-security@example.com' -DelayMilliseconds 0 -Confirm:$false)
    $mails = @(Get-Requests 'POST *sendMail')
    Assert-Equal 2 $mails.Count 'mails sent'
    Assert-True (@($result | Where-Object { $_.Sent }).Count -eq 2) 'both marked sent'
    $bodies = $mails | ForEach-Object { $_.Body | ConvertFrom-Json }
    $toMary = $bodies | Where-Object { $_.message.toRecipients[0].emailAddress.address -eq 'mary.manager@example.com' }
    Assert-True ($toMary.message.body.content -like '*Hello Mary Manager*Phishing Fundamentals*Password Hygiene*') 'mail to Mary'
    Assert-Equal 'Overdue security awareness training in your team' $toMary.message.subject 'subject'
    $toFallback = $bodies | Where-Object { $_.message.toRecipients[0].emailAddress.address -eq 'it-security@example.com' }
    Assert-True ($toFallback.message.body.content -like '*Joan &lt;Example&gt;*') 'encoded name'
    Assert-Equal 'Bearer graph-token' $mails[0].Headers.Authorization 'Graph token'
}

Test-Case 'the real HTTP function refuses plain HTTP before connecting' {
    $message = ''
    try { $null = & $script:RealInvokeHttpJson -Method GET -Uri 'http://example.com/api' } catch { $message = $_.Exception.Message }
    Assert-True ($message -like 'Refusing a non-HTTPS URL*') "message: $message"
}

Test-Case 'the real HTTP function reads errors, Retry-After and UTF-8 from a local server' {
    # A tiny HTTP server on 127.0.0.1 in a background runspace answers two requests.
    $listener = New-Object System.Net.Sockets.TcpListener ([System.Net.IPAddress]::Loopback, 0)
    $listener.Start()
    $port = ([System.Net.IPEndPoint] $listener.LocalEndpoint).Port
    $name = 'J' + [char] 0x00FC + 'rgen Example'
    $runspace = [powershell]::Create()
    $null = $runspace.AddScript({
        param($listener, $name)
        $answers = @(
            @{ Status = '429 Too Many Requests'; Extra = "Retry-After: 3`r`n"; Body = '{"error":{"code":"TOO_MANY_REQUESTS","message":"Too many requests."}}' },
            @{ Status = '200 OK'; Extra = ''; Body = '{"data":[{"name":"' + $name + '"}]}' }
        )
        foreach ($answer in $answers) {
            $client = $listener.AcceptTcpClient()
            $stream = $client.GetStream()
            $reader = New-Object System.IO.StreamReader($stream)
            while ($reader.ReadLine()) { }
            $body = [Text.Encoding]::UTF8.GetBytes($answer.Body)
            $head = "HTTP/1.1 $($answer.Status)`r`nContent-Type: application/json`r`n$($answer.Extra)Content-Length: $($body.Length)`r`nConnection: close`r`n`r`n"
            $bytes = [Text.Encoding]::ASCII.GetBytes($head) + $body
            $stream.Write($bytes, 0, $bytes.Length)
            $stream.Flush()
            $client.Close()
        }
    }).AddArgument($listener).AddArgument($name)
    $handle = $runspace.BeginInvoke()
    try {
        $first = & $script:RealInvokeHttpJson -Method GET -Uri "http://127.0.0.1:$port/api/v1/company/users"
        Assert-Equal 429 $first.StatusCode 'status of the error answer'
        Assert-Equal '3' ([string] $first.RetryAfter) 'Retry-After'
        Assert-True ($first.Content -like '*TOO_MANY_REQUESTS*') 'error body'
        $second = & $script:RealInvokeHttpJson -Method GET -Uri "http://127.0.0.1:$port/api/v1/company/users"
        Assert-Equal 200 $second.StatusCode 'status'
        Assert-Equal $name ($second.Content | ConvertFrom-Json).data[0].name 'UTF-8 name'
    }
    finally {
        # Stop the listener first: a server still waiting in AcceptTcpClient would block Dispose.
        $listener.Stop()
        $null = $handle.AsyncWaitHandle.WaitOne(5000)
        $runspace.Dispose()
    }
}

$env:EMPOWSEC_API_KEY = $null
$env:EMPOWSEC_BASE_URL = $null
$env:GRAPH_TENANT_ID = $null
$env:GRAPH_CLIENT_ID = $null
$env:GRAPH_CLIENT_SECRET = $null

Write-Host ("{0} passed, {1} failed (PowerShell {2})" -f $script:Passed, $script:Failed, $PSVersionTable.PSVersion)
if ($script:Failed -gt 0) { exit 1 }
