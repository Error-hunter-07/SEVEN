$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot
$cache = Join-Path $root '.cache/voice'
New-Item -ItemType Directory -Force $cache | Out-Null
& "$root/.venv/Scripts/python.exe" -m pip install -r "$PSScriptRoot/requirements.txt"
if ($LASTEXITCODE) { throw "Voice dependency installation failed" }

function Install-SevenVoiceAsset($asset, $sha) {
    $path = Join-Path $cache (Split-Path $asset -Leaf)
    if (!(Test-Path $path) -or (Get-FileHash $path).Hash -ne $sha) {
        curl.exe -fLsS --retry 2 "https://github.com/k2-fsa/sherpa-onnx/releases/download/$asset" -o "$path.part"
        if ($LASTEXITCODE -or (Get-FileHash "$path.part").Hash -ne $sha) { throw "Invalid asset: $asset" }
        Move-Item -LiteralPath "$path.part" -Destination $path -Force
    }
    if ($path.EndsWith('.bz2')) {
        tar.exe -xf $path -C $cache
        if ($LASTEXITCODE) { throw "Could not extract $asset" }
    }
}

Install-SevenVoiceAsset 'asr-models/silero_vad.onnx' '9E2449E1087496D8D4CABA907F23E0BD3F78D91FA552479BB9C23AC09CBB1FD6'
Install-SevenVoiceAsset 'tts-models/sherpa-onnx-supertonic-3-tts-int8-2026-05-11.tar.bz2' '82FA96F91C4EF8ABAAE3A14A3F4153FACF88BED821D1F7331CEC2700F432C427'
Install-SevenVoiceAsset 'asr-models/sherpa-onnx-qwen3-asr-0.6B-int8-2026-03-25.tar.bz2' '393F8A14E2F5FB96746AAAB342997A40641001FBD5BF9592A080A8329178EE96'
