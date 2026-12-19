# Start a local llama-server with Qwen3.5-9B (vision) for vlm_extract.py.
# Usage: powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\vlm_server.ps1
$snap = Join-Path $HOME '.cache\huggingface\hub\models--unsloth--Qwen3.5-9B-GGUF\snapshots\3885219b6810b007914f3a7950a8d1b469d598a5'
$bin = Join-Path $HOME '.unsloth\llama.cpp\build\bin\Release'
$env:PATH = (Join-Path $HOME '.unsloth\studio\unsloth_studio\Lib\site-packages\torch\lib') + ';' + $env:PATH
& (Join-Path $bin 'llama-server.exe') `
    -m (Join-Path $snap 'Qwen3.5-9B-UD-IQ2_XXS.gguf') `
    --mmproj (Join-Path $snap 'mmproj-F16.gguf') `
    -ngl 99 -c 8192 --image-max-tokens 2048 --reasoning off `
    --host 127.0.0.1 --port 8089
