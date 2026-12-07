param([string] $Flavor, [string] $Revision)
$ErrorActionPreference = 'Stop'
function Invoke-Tool($program, [array]$arguments) {
    & $program @arguments
    if ($LASTEXITCODE -ne 0) { throw "$program failed ($LASTEXITCODE)" }
}

$root = $env:GITHUB_WORKSPACE
$fixture = Join-Path $root '.github/readline-review'
$src = Join-Path $root 'source'
$work = Join-Path $env:RUNNER_TEMP 'readline-test'
$pkg = Join-Path $work 'runtime'
$compilerDir = Join-Path $work 'compiler'
New-Item -ItemType Directory $compilerDir -Force | Out-Null
$runtimeZip = @(Get-ChildItem "$root/packages/php-8*.zip")
$develZip = @(Get-ChildItem "$root/packages/php-devel-pack-*.zip")
if ($runtimeZip.Count -ne 1 -or $develZip.Count -ne 1) { throw 'Expected a matched runtime ZIP and devel ZIP' }
Write-Host "Testing $($runtimeZip.Name), SHA256=$((Get-FileHash $runtimeZip[0].FullName).Hash)"
Expand-Archive $runtimeZip[0].FullName $pkg
Expand-Archive $develZip[0].FullName "$work/devel"
$sdk = (Get-ChildItem "$work/devel" -Directory).FullName
$phpLib = if ($Flavor -eq 'ts') { "$pkg/dev/php8ts.lib" } else { "$pkg/dev/php8.lib" }

$vswhere = (${env:ProgramFiles(x86)} + '\Microsoft Visual Studio\Installer\vswhere.exe')
$vs = & $vswhere -latest -prerelease -products '*' -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath
Import-Module "$vs\Common7\Tools\Microsoft.VisualStudio.DevShell.dll"
Enter-VsDevShell -VsInstallPath $vs -SkipAutomaticLocation -DevCmdArguments '-arch=amd64 -host_arch=amd64'
Set-Location $compilerDir
$flags = @('/nologo','/MD','/O2','/D_WINDOWS','/DWINDOWS=1','/DZEND_WIN32=1','/DPHP_WIN32=1','/DWIN32','/D_MBCS','/D_USE_MATH_DEFINES','/DZEND_DEBUG=0','/DNDEBUG','/DZEND_ENABLE_STATIC_TSRMLS_CACHE=1','/DFD_SETSIZE=256','/DENABLE_INTSAFE_SIGNED_FUNCTIONS','/Zc:preprocessor','/wd4996')
if ($Flavor -eq 'ts') { $flags += '/DZTS=1' }
foreach ($inc in @('','\main','\Zend','\TSRM','\ext')) {
    $flags += "/I$src$inc"
    $flags += "/I$sdk\include$inc"
}
# Restore the generated build headers alongside their matching source headers.
$includeRoot = "$sdk/include"
foreach ($header in Get-ChildItem $includeRoot -Recurse -File -Filter '*.h') {
    $relative = [IO.Path]::GetRelativePath($includeRoot, $header.FullName)
    $target = Join-Path $src $relative
    if (!(Test-Path -LiteralPath $target)) {
        New-Item -ItemType Directory (Split-Path $target) -Force | Out-Null
        Copy-Item -LiteralPath $header.FullName -Destination $target
    }
}
$flags += "/I$compilerDir"
$openssl = "$compilerDir/openssl"
New-Item -ItemType Directory $openssl | Out-Null
Invoke-WebRequest 'https://raw.githubusercontent.com/openssl/openssl/17b1bb350226597ba99c8670164dc63576f0d715/ms/applink.c' -OutFile "$openssl/applink.c"
$probe = "$compilerDir/review_probe.dll"
Invoke-Tool cl.exe ($flags + @('/LD', "$fixture/probe.c", '/link', "/OUT:$probe", $phpLib))

# Build identical CLI consumers with the WinEditLine build-time flag on and off.
# Both consume the same packaged PHP DLL with its real built-in readline extension.
$shared = @('php_cli_server','php_http_parser','php_cli_process_title','ps_title')
$sources = @($shared | ForEach-Object { "$src/sapi/cli/$_.c" })
Invoke-Tool cl.exe ($flags + @('/c', "$fixture/main.c", "$fixture/dll_host.c") + $sources)
$objects = @($shared | ForEach-Object { "$_.obj" })
$linkFlags = @('/nologo','/machine:x64','/stack:67108864',$phpLib,'kernel32.lib','user32.lib','advapi32.lib','shell32.lib','ws2_32.lib')
foreach ($variant in @('headers','no-headers')) {
    $dir = "$work/$variant"
    New-Item -ItemType Directory $dir | Out-Null
    $variantFlags = if ($variant -eq 'headers') { @('/DHAVE_LIBEDIT=1') } else { @('/UHAVE_LIBEDIT') }
    Invoke-Tool cl.exe ($flags + $variantFlags + @('/c', "$src/sapi/cli/php_cli.c"))
    Invoke-Tool link.exe ($linkFlags + @('/subsystem:console', "/out:$dir/php.exe", 'main.obj', 'php_cli.obj') + $objects)
}
# A native EXE supplies its own callbacks before invoking the public CLI entry point.
Invoke-Tool cl.exe ($flags + @('/c', "$fixture/external-shell.c"))
Invoke-Tool link.exe ($linkFlags + @('/subsystem:console', "/out:$compilerDir/external-shell.exe", 'external-shell.obj', 'php_cli.obj') + $objects)
Invoke-Tool cl.exe ($flags + @('/c', '/DSHELL_IN_DLL', '/Foexternal-shell-in-dll.obj', "$fixture/external-shell.c"))
Invoke-Tool link.exe ($linkFlags + @('/dll', "/out:$compilerDir/shell-owner.dll", '/implib:shell-owner.lib', 'external-shell-in-dll.obj', 'php_cli.obj') + $objects)
Invoke-Tool cl.exe @('/nologo', '/MD', "$fixture/external-shell-loader.c", 'shell-owner.lib', "/Fe$compilerDir/shell-loader.exe")
$env:PATH = "$pkg;$env:PATH"
Set-Location $root
Invoke-Tool python @("$fixture/external-shell.py", "$compilerDir", $Revision, $Flavor, "$root/readline-results.json")
