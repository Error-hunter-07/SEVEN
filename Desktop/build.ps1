$ErrorActionPreference = 'Stop'
$env:Path = "$HOME\.cargo\bin;$env:Path"
if (-not (Get-Command cmake -ErrorAction SilentlyContinue)) {
    $vswhere = "${env:ProgramFiles(x86)}\Microsoft Visual Studio\Installer\vswhere.exe"
    $vs = & $vswhere -latest -products '*' -requires Microsoft.VisualStudio.Component.VC.CMake.Project -property installationPath
    if ($vs) { $env:Path += ";$vs\Common7\IDE\CommonExtensions\Microsoft\CMake\CMake\bin" }
}
cargo build --locked --manifest-path "$PSScriptRoot\Cargo.toml"
exit $LASTEXITCODE
