param([switch]$Install)
$ErrorActionPreference = 'Stop'
$settingsPath = Join-Path $env:LOCALAPPDATA 'Virtus\device-token.dpapi'
$scriptPath = Join-Path $PSScriptRoot 'virtus_activitywatch.py'
$endpoint = 'https://adridebian.tailce1917.ts.net'

if ($Install -or -not (Test-Path $settingsPath)) {
    $secureToken = Read-Host 'Pegá el token creado en Virtus > Dispositivos' -AsSecureString
    if ($secureToken.Length -ne 43) { throw 'El token no tiene el formato esperado.' }
    New-Item -ItemType Directory -Force -Path (Split-Path $settingsPath) | Out-Null
    $secureToken | ConvertFrom-SecureString | Set-Content -NoNewline -Encoding ascii $settingsPath
}

$secureToken = Get-Content -Raw $settingsPath | ConvertTo-SecureString
$pointer = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secureToken)
try {
    $env:VIRTUS_ENDPOINT = $endpoint
    $env:VIRTUS_TOKEN = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($pointer)
    if ($Install) {
        $action = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument "-NoProfile -ExecutionPolicy Bypass -File `"$PSCommandPath`""
        $trigger = New-ScheduledTaskTrigger -AtLogOn -User "$env:USERDOMAIN\$env:USERNAME"
        $settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit (New-TimeSpan -Days 0) -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1)
        Register-ScheduledTask -TaskName 'Virtus ActivityWatch' -Action $action -Trigger $trigger -Settings $settings -Description 'Envía a Virtus actividad resumida de ActivityWatch.' -Force | Out-Null
        Start-ScheduledTask -TaskName 'Virtus ActivityWatch'
        Write-Host 'Virtus se iniciará con tu sesión de Windows.'
    } else {
        & py -3 $scriptPath
    }
} finally {
    [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($pointer)
    Remove-Item Env:\VIRTUS_TOKEN -ErrorAction SilentlyContinue
}
