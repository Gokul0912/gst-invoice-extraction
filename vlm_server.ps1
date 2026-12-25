# Start a local llama.cpp vision server for vlm_extract.py.
param(
    [Parameter(Mandatory)][string]$ServerPath,
    [Parameter(Mandatory)][string]$ModelPath,
    [Parameter(Mandatory)][string]$ProjectorPath,
    [string]$TorchLib
)

if ($TorchLib) {
    $env:PATH = $TorchLib + ';' + $env:PATH
}
& $ServerPath -m $ModelPath --mmproj $ProjectorPath `
    -ngl 99 -c 8192 --image-max-tokens 2048 --reasoning off `
    --host 127.0.0.1 --port 8089
