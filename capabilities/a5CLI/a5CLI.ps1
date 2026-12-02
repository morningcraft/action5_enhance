# Host wrapper for the C5 CLI installed by the Action 5 Pro Workbench.

function Find-Adb {
    $bundled = Join-Path $PSScriptRoot 'platform-tools\adb.exe'
    if (Test-Path -LiteralPath $bundled -PathType Leaf) { return $bundled }

    $application = Get-Command -Name adb -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($application) { return $application.Source }

    if ($env:LOCALAPPDATA) {
        $sdk = Join-Path $env:LOCALAPPDATA 'Android\Sdk\platform-tools\adb.exe'
        if (Test-Path -LiteralPath $sdk -PathType Leaf) { return $sdk }
    }
    if ($env:USERPROFILE) {
        $download = Join-Path $env:USERPROFILE 'Downloads\platform-tools\adb.exe'
        if (Test-Path -LiteralPath $download -PathType Leaf) { return $download }
    }
}

$adb = ''
$serial = ''
$transportId = ''
$c5Args = @()
for ($i = 0; $i -lt $args.Count; $i++) {
    $option = [string]$args[$i]
    if ($option -in '-Adb', '-Serial', '-TransportId') {
        if (($i + 1) -ge $args.Count -or [string]::IsNullOrEmpty([string]$args[$i + 1])) {
            [Console]::Error.WriteLine("C5 option $option requires a value.")
            exit 2
        }
        $i++
        switch ($option) {
            '-Adb' { $adb = [string]$args[$i] }
            '-Serial' { $serial = [string]$args[$i] }
            '-TransportId' { $transportId = [string]$args[$i] }
        }
    } else {
        $c5Args += $option
    }
}

if ($serial -and $transportId) {
    [Console]::Error.WriteLine('Choose one of -Serial and -TransportId.')
    exit 2
}
$target = @()
if ($transportId) {
    if ($transportId -cnotmatch '\A[1-9][0-9]*\z') {
        [Console]::Error.WriteLine('-TransportId requires a positive integer.')
        exit 2
    }
    $target = @('-t', $transportId)
} elseif ($serial) {
    $target = @('-s', $serial)
}

if ($c5Args.Count -eq 0) { $c5Args = @('help') }
# ADB joins shell arguments before execution. C5 accepts only command and
# module names and numeric values, so reject shell syntax before sending them.
foreach ($argument in $c5Args) {
    if ($argument -cnotmatch '\A[A-Za-z0-9_-]+\z') {
        [Console]::Error.WriteLine('C5 arguments must contain only letters, digits, underscores or hyphens.')
        exit 2
    }
}
if ($c5Args[0] -ceq 'set_charge' -and $target.Count -eq 0 -and -not $env:ANDROID_SERIAL) {
    [Console]::Error.WriteLine('set_charge requires -Serial, -TransportId or ANDROID_SERIAL.')
    exit 2
}

if (-not $adb) { $adb = Find-Adb }
if (-not $adb -or -not (Test-Path -LiteralPath $adb -PathType Leaf)) {
    [Console]::Error.WriteLine('ADB executable missing. Specify its path with -Adb.')
    exit 1
}
$adb = (Get-Item -LiteralPath $adb).FullName

if ($c5Args[0] -ceq 'get_status') {
    $output = & $adb @target shell /data/local/a5-2x/a5CLI/a5CLI @c5Args
    $status = $LASTEXITCODE
    if ($status -ne 0) {
        $output | Write-Output
        exit $status
    }
    try {
        $json = ConvertFrom-Json -InputObject ($output -join "`n") -ErrorAction Stop
        ConvertTo-Json -InputObject $json -Depth 100
    } catch {
        $output | Write-Output
    }
    exit 0
} else {
    & $adb @target shell /data/local/a5-2x/a5CLI/a5CLI @c5Args
    exit $LASTEXITCODE
}
