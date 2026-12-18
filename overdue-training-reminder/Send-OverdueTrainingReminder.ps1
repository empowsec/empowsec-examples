<#
.SYNOPSIS
    E-mails each manager a list of their people with overdue EmpowSec training (Microsoft Graph sendMail).

.DESCRIPTION
    1. Lists the active members of your company (EmpowSec Company API, GET /api/v1/company/users).
    2. Reads each member's training assignments (GET /api/v1/company/users/{id}/training) and keeps the
       assignments with is_overdue = true.
    3. Looks up each person's manager in Microsoft Entra ID (Graph, $expand=manager).
    4. Sends one e-mail per manager from a shared mailbox (Graph sendMail).

    Run it with -WhatIf first: it reads everything and shows who would get which reminder, and sends
    nothing. Works in Windows PowerShell 5.1 and PowerShell 7.

    Secrets come from environment variables only:
      EMPOWSEC_API_KEY (csk_..., scope users:read)  or  EMPOWSEC_CLIENT_ID + EMPOWSEC_CLIENT_SECRET
      GRAPH_TENANT_ID, GRAPH_CLIENT_ID, GRAPH_CLIENT_SECRET (app registration, see README.md)

    Copyright (c) 2026 EmpowSec Corporation. MIT License.

.PARAMETER From
    Mailbox the reminders are sent from, for example security-awareness@example.com. Default: $env:GRAPH_SENDER.

.PARAMETER FallbackRecipient
    Receives the reminders of people without a manager in Entra ID. Without it, those people are listed
    in the output and skipped.

.PARAMETER Department
    Only members of this department (exact name as in EmpowSec).

.PARAMETER MinDaysOverdue
    Only assignments at least this many days past their due date (default 0 = every overdue assignment).

.PARAMETER DelayMilliseconds
    Pause between the per-member requests so the run stays under the API limit of 60 requests a
    minute (default 1100).

.EXAMPLE
    ./Send-OverdueTrainingReminder.ps1 -From security-awareness@example.com -WhatIf

.EXAMPLE
    ./Send-OverdueTrainingReminder.ps1 -From security-awareness@example.com -FallbackRecipient it-security@example.com -MinDaysOverdue 3
#>
[CmdletBinding(SupportsShouldProcess = $true)]
param(
    [string] $From = $env:GRAPH_SENDER,
    [string] $FallbackRecipient = $env:REMINDER_FALLBACK_RECIPIENT,
    [string] $Department,
    [ValidateRange(0, 3650)] [int] $MinDaysOverdue = 0,
    [string] $Subject = 'Overdue security awareness training in your team',
    [string] $AppUrl = 'https://app.empowsec.com',
    [ValidateRange(0, 60000)] [int] $DelayMilliseconds = 1100
)

Set-StrictMode -Version 3.0

$script:EmpowSecBaseUrl = 'https://app.empowsec.com'
if ($env:EMPOWSEC_BASE_URL) { $script:EmpowSecBaseUrl = $env:EMPOWSEC_BASE_URL.TrimEnd('/') }
$script:GraphUrl = 'https://graph.microsoft.com/v1.0'
$script:LoginUrl = 'https://login.microsoftonline.com'
$script:EmpowSecToken = $null
$script:GraphToken = $null
$script:MaxRetries = 3

function Invoke-HttpJson {
    <# One HTTP request. Returns StatusCode, Content (UTF-8 text) and RetryAfter; never throws for HTTP errors. #>
    [CmdletBinding()]
    param(
        [Parameter(Mandatory = $true)] [string] $Method,
        [Parameter(Mandatory = $true)] [string] $Uri,
        [hashtable] $Headers = @{},
        [string] $Body,
        [string] $ContentType = 'application/json'
    )
    if (-not ($Uri.StartsWith('https://') -or $Uri -match '^http://(localhost|127\.0\.0\.1)[:/]')) {
        throw "Refusing a non-HTTPS URL: $Uri"
    }
    $parameters = @{
        Method             = $Method
        Uri                = $Uri
        Headers            = $Headers
        UseBasicParsing    = $true
        TimeoutSec         = 60
        MaximumRedirection = 0
        ErrorAction        = 'Stop'
    }
    if ($Body) {
        $parameters.Body = [Text.Encoding]::UTF8.GetBytes($Body)
        $parameters.ContentType = $ContentType
    }
    if ($PSVersionTable.PSVersion.Major -ge 7) { $parameters.SkipHttpErrorCheck = $true }

    $status = 0; $bytes = [byte[]]@(); $retryAfter = $null
    try {
        $response = Invoke-WebRequest @parameters
        $status = [int] $response.StatusCode
        $bytes = $response.RawContentStream.ToArray()
        $retryAfter = $response.Headers['Retry-After']
    }
    catch [System.Net.WebException] {
        # Windows PowerShell 5.1 throws for 4xx/5xx; the answer is still readable.
        $errorResponse = $_.Exception.Response
        if ($null -eq $errorResponse) { throw }
        $status = [int] $errorResponse.StatusCode
        $retryAfter = $errorResponse.Headers['Retry-After']
        # Invoke-WebRequest has already read the error body into ErrorDetails.
        if ($_.ErrorDetails -and $_.ErrorDetails.Message) { $bytes = [Text.Encoding]::UTF8.GetBytes($_.ErrorDetails.Message) }
    }
    if ($retryAfter -is [array]) { $retryAfter = $retryAfter[0] }
    [pscustomobject]@{
        StatusCode = $status
        Content    = [Text.Encoding]::UTF8.GetString($bytes)
        RetryAfter = $retryAfter
    }
}

function Invoke-WithRetry {
    <# Sends a request; waits and repeats on 429 (Retry-After) and 5xx (backoff). Returns the parsed JSON. #>
    [CmdletBinding()]
    param(
        [Parameter(Mandatory = $true)] [string] $Method,
        [Parameter(Mandatory = $true)] [string] $Uri,
        [hashtable] $Headers = @{},
        [string] $Body,
        [string] $ContentType = 'application/json',
        [string] $Service = 'EmpowSec'
    )
    for ($attempt = 0; ; $attempt++) {
        $answer = Invoke-HttpJson -Method $Method -Uri $Uri -Headers $Headers -Body $Body -ContentType $ContentType
        $retryable = $answer.StatusCode -eq 429 -or $answer.StatusCode -ge 500
        if ($retryable -and $attempt -lt $script:MaxRetries -and ($answer.StatusCode -eq 429 -or $Method -eq 'GET')) {
            $wait = [math]::Pow(2, $attempt)
            $seconds = 0
            if ($answer.RetryAfter -and [int]::TryParse([string] $answer.RetryAfter, [ref] $seconds)) { $wait = $seconds }
            Write-Verbose ("{0} answered HTTP {1}; waiting {2} s" -f $Service, $answer.StatusCode, $wait)
            Start-Sleep -Seconds ([math]::Min($wait, 120))
            continue
        }
        if ($answer.StatusCode -ge 200 -and $answer.StatusCode -lt 300) {
            if ($answer.Content) { return ($answer.Content | ConvertFrom-Json) }
            return $null
        }
        $code = ''
        try {
            $parsed = $answer.Content | ConvertFrom-Json
            if ($parsed.PSObject.Properties['error']) {
                if ($parsed.error -is [string]) { $code = $parsed.error }
                elseif ($parsed.error.PSObject.Properties['code']) { $code = "$($parsed.error.code): $($parsed.error.message)" }
            }
        }
        catch { $code = '' }
        # The URL path is safe to show; query strings and headers (credentials) are not printed.
        throw ("{0} answered HTTP {1} for {2} {3} {4}" -f $Service, $answer.StatusCode, $Method, ([uri] $Uri).AbsolutePath, $code)
    }
}

function Get-EmpowSecAuthHeader {
    if ($env:EMPOWSEC_API_KEY) {
        return @{ Authorization = "Bearer $($env:EMPOWSEC_API_KEY)"; Accept = 'application/json' }
    }
    if (-not ($env:EMPOWSEC_CLIENT_ID -and $env:EMPOWSEC_CLIENT_SECRET)) {
        throw 'Set EMPOWSEC_API_KEY, or EMPOWSEC_CLIENT_ID and EMPOWSEC_CLIENT_SECRET.'
    }
    if ($null -eq $script:EmpowSecToken) {
        $body = @{ grant_type = 'client_credentials'; client_id = $env:EMPOWSEC_CLIENT_ID; client_secret = $env:EMPOWSEC_CLIENT_SECRET } | ConvertTo-Json
        $token = Invoke-WithRetry -Method POST -Uri "$script:EmpowSecBaseUrl/api/v1/company/oauth/token" -Headers @{ Accept = 'application/json' } -Body $body
        $script:EmpowSecToken = $token.access_token
    }
    @{ Authorization = "Bearer $script:EmpowSecToken"; Accept = 'application/json' }
}

function Invoke-EmpowSecApi {
    param([Parameter(Mandatory = $true)] [string] $Path, [hashtable] $Query = @{})
    $pairs = foreach ($key in ($Query.Keys | Sort-Object)) {
        '{0}={1}' -f $key, [uri]::EscapeDataString([string] $Query[$key])
    }
    $uri = $script:EmpowSecBaseUrl + $Path
    if ($pairs) { $uri += '?' + ($pairs -join '&') }
    Invoke-WithRetry -Method GET -Uri $uri -Headers (Get-EmpowSecAuthHeader)
}

function Get-GraphAuthHeader {
    if ($null -eq $script:GraphToken) {
        foreach ($name in 'GRAPH_TENANT_ID', 'GRAPH_CLIENT_ID', 'GRAPH_CLIENT_SECRET') {
            if (-not [Environment]::GetEnvironmentVariable($name)) { throw "Set $name (see README.md)." }
        }
        $form = 'grant_type=client_credentials&scope={0}&client_id={1}&client_secret={2}' -f `
            [uri]::EscapeDataString('https://graph.microsoft.com/.default'),
            [uri]::EscapeDataString($env:GRAPH_CLIENT_ID),
            [uri]::EscapeDataString($env:GRAPH_CLIENT_SECRET)
        $uri = '{0}/{1}/oauth2/v2.0/token' -f $script:LoginUrl, [uri]::EscapeDataString($env:GRAPH_TENANT_ID)
        $token = Invoke-WithRetry -Method POST -Uri $uri -Body $form -ContentType 'application/x-www-form-urlencoded' -Service 'Microsoft Entra ID'
        $script:GraphToken = $token.access_token
    }
    @{ Authorization = "Bearer $script:GraphToken"; Accept = 'application/json' }
}

function ConvertTo-UtcDate {
    <# PowerShell 7 turns ISO dates in JSON into [datetime] already; Windows PowerShell 5.1 leaves strings. #>
    param([Parameter(Mandatory = $true)] $Value)
    if ($Value -is [datetime]) { return $Value.ToUniversalTime() }
    [datetime]::Parse([string] $Value, [Globalization.CultureInfo]::InvariantCulture, [Globalization.DateTimeStyles]::AdjustToUniversal)
}

function Get-OverdueTraining {
    <# Every overdue assignment of the active members: one object per person and course. #>
    [CmdletBinding()]
    param([string] $Department, [int] $MinDaysOverdue = 0, [int] $DelayMilliseconds = 1100, [datetime] $Now = [datetime]::UtcNow)
    $query = @{ active = 'true'; per_page = 100; page = 1 }
    if ($Department) { $query.department = $Department }
    $members = New-Object System.Collections.Generic.List[object]
    do {
        $page = Invoke-EmpowSecApi -Path '/api/v1/company/users' -Query $query
        foreach ($user in $page.data) { $members.Add($user) }
        $query.page++
    } while ($page.meta.current_page -lt $page.meta.last_page -and @($page.data).Count -gt 0)
    Write-Verbose ("{0} active members" -f $members.Count)

    foreach ($user in $members) {
        if ($DelayMilliseconds -gt 0) { Start-Sleep -Milliseconds $DelayMilliseconds }
        $training = Invoke-EmpowSecApi -Path ("/api/v1/company/users/{0}/training" -f [int] $user.id)
        if ($training.data.summary.overdue -eq 0) { continue }
        foreach ($assignment in $training.data.assignments) {
            if (-not $assignment.is_overdue) { continue }
            $daysOverdue = 0
            if ($assignment.due_at) {
                $due = ConvertTo-UtcDate $assignment.due_at
                $daysOverdue = [math]::Max(0, [int][math]::Floor(($Now - $due).TotalDays))
            }
            if ($daysOverdue -lt $MinDaysOverdue) { continue }
            [pscustomobject]@{
                UserId      = $user.id
                Name        = $user.name
                Email       = $user.email
                Department  = $user.department
                Course      = $assignment.course.title
                DueAt       = $assignment.due_at
                DaysOverdue = $daysOverdue
                Escalated   = [bool] $assignment.is_escalated
            }
        }
    }
}

function Get-EntraManager {
    <# The manager of a user found by mail or userPrincipalName, or $null. #>
    param([Parameter(Mandatory = $true)] [string] $Email)
    $escaped = $Email.Replace("'", "''")
    $filter = [uri]::EscapeDataString("mail eq '$escaped' or userPrincipalName eq '$escaped'")
    $uri = "$script:GraphUrl/users?`$filter=$filter&`$select=id,mail&`$expand=manager(`$select=displayName,mail)"
    $found = Invoke-WithRetry -Method GET -Uri $uri -Headers (Get-GraphAuthHeader) -Service 'Microsoft Graph'
    foreach ($entry in @($found.value)) {
        if ($entry.PSObject.Properties['manager'] -and $entry.manager -and $entry.manager.mail) {
            return [pscustomobject]@{ Name = $entry.manager.displayName; Email = $entry.manager.mail }
        }
    }
    $null
}

function ConvertTo-ReminderHtml {
    param([Parameter(Mandatory = $true)] [string] $ManagerName, [Parameter(Mandatory = $true)] [object[]] $Items, [string] $AppUrl)
    $encode = { param($text) [System.Net.WebUtility]::HtmlEncode([string] $text) }
    $rows = foreach ($item in ($Items | Sort-Object Name, DueAt)) {
        $due = ''
        if ($item.DueAt) { $due = (ConvertTo-UtcDate $item.DueAt).ToString('yyyy-MM-dd') }
        '<tr><td>{0}</td><td>{1}</td><td>{2}</td><td>{3}</td></tr>' -f (& $encode $item.Name), (& $encode $item.Course), $due, $item.DaysOverdue
    }
    @(
        "<p>Hello $(& $encode $ManagerName),</p>"
        '<p>The following security awareness training in your team is past its due date. Please remind the people concerned to finish it.</p>'
        '<table border="1" cellpadding="4" cellspacing="0"><tr><th>Person</th><th>Course</th><th>Due</th><th>Days overdue</th></tr>'
        $rows
        '</table>'
        "<p>They find their training at <a href=`"$(& $encode $AppUrl)`">$(& $encode $AppUrl)</a>.</p>"
        '<p>This is an automated message.</p>'
    ) -join "`n"
}

function Send-ReminderMail {
    [CmdletBinding(SupportsShouldProcess = $true)]
    param(
        [Parameter(Mandatory = $true)] [string] $From,
        [Parameter(Mandatory = $true)] [string] $Recipient,
        [Parameter(Mandatory = $true)] [string] $Subject,
        [Parameter(Mandatory = $true)] [string] $Html,
        [int] $Count
    )
    if (-not $PSCmdlet.ShouldProcess($Recipient, "Send a reminder about $Count overdue assignment(s)")) { return $false }
    $message = @{
        message         = @{
            subject      = $Subject
            body         = @{ contentType = 'HTML'; content = $Html }
            toRecipients = @(@{ emailAddress = @{ address = $Recipient } })
        }
        saveToSentItems = $true
    } | ConvertTo-Json -Depth 6
    $uri = '{0}/users/{1}/sendMail' -f $script:GraphUrl, [uri]::EscapeDataString($From)
    $null = Invoke-WithRetry -Method POST -Uri $uri -Headers (Get-GraphAuthHeader) -Body $message -Service 'Microsoft Graph'
    $true
}

function Invoke-OverdueTrainingReminder {
    [CmdletBinding(SupportsShouldProcess = $true)]
    param(
        [string] $From,
        [string] $FallbackRecipient,
        [string] $Department,
        [int] $MinDaysOverdue = 0,
        [string] $Subject = 'Overdue security awareness training in your team',
        [string] $AppUrl = 'https://app.empowsec.com',
        [int] $DelayMilliseconds = 1100
    )
    if (-not $From) { throw 'Set -From or GRAPH_SENDER to the mailbox the reminders come from.' }
    $null = Get-EmpowSecAuthHeader  # fail early without credentials

    $overdue = @(Get-OverdueTraining -Department $Department -MinDaysOverdue $MinDaysOverdue -DelayMilliseconds $DelayMilliseconds)
    Write-Verbose ("{0} overdue assignments" -f $overdue.Count)
    if ($overdue.Count -eq 0) { return }

    $groups = @{}
    foreach ($person in ($overdue | Group-Object Email)) {
        $manager = Get-EntraManager -Email $person.Name
        if ($null -eq $manager -and $FallbackRecipient) {
            $manager = [pscustomobject]@{ Name = 'colleague'; Email = $FallbackRecipient }
        }
        $key = '(no manager)'
        if ($manager) { $key = $manager.Email.ToLowerInvariant() }
        if (-not $groups.ContainsKey($key)) { $groups[$key] = @{ Manager = $manager; Items = @() } }
        $groups[$key].Items += $person.Group
    }

    foreach ($key in ($groups.Keys | Sort-Object)) {
        $group = $groups[$key]
        $people = @($group.Items | Select-Object -ExpandProperty Email -Unique).Count
        $sent = $false
        if ($group.Manager) {
            $html = ConvertTo-ReminderHtml -ManagerName $group.Manager.Name -Items $group.Items -AppUrl $AppUrl
            $sent = Send-ReminderMail -From $From -Recipient $group.Manager.Email -Subject $Subject -Html $html -Count $group.Items.Count
        }
        [pscustomobject]@{
            Recipient   = $key
            People      = $people
            Assignments = $group.Items.Count
            Names       = (@($group.Items | Select-Object -ExpandProperty Name -Unique) -join ', ')
            Sent        = [bool] $sent
        }
    }
}

# Run unless the file is dot-sourced (the tests load the functions that way).
if ($MyInvocation.InvocationName -ne '.') {
    [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
    Invoke-OverdueTrainingReminder -From $From -FallbackRecipient $FallbackRecipient -Department $Department `
        -MinDaysOverdue $MinDaysOverdue -Subject $Subject -AppUrl $AppUrl -DelayMilliseconds $DelayMilliseconds
}
