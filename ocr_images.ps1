param([Parameter(Mandatory=$true)][string]$Folder, [switch]$Upscale,
      [switch]$EnhancedOnly, [switch]$RectifiedOnly)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$fileType = [Windows.Storage.StorageFile, Windows.Storage, ContentType=WindowsRuntime]
$streamType = [Windows.Storage.Streams.IRandomAccessStream, Windows.Storage.Streams, ContentType=WindowsRuntime]
$decoderType = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics.Imaging, ContentType=WindowsRuntime]
$bitmapType = [Windows.Graphics.Imaging.SoftwareBitmap, Windows.Graphics.Imaging, ContentType=WindowsRuntime]
$resultType = [Windows.Media.Ocr.OcrResult, Windows.Media.Ocr, ContentType=WindowsRuntime]
$engine = [Windows.Media.Ocr.OcrEngine, Windows.Media.Ocr, ContentType=WindowsRuntime]::TryCreateFromUserProfileLanguages()
$asTask = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.IsGenericMethodDefinition -and
    $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
} | Select-Object -First 1

function Wait-OcrOperation($Operation, [type]$ResultType) {
    $task = $asTask.MakeGenericMethod($ResultType).Invoke($null, @($Operation))
    $task.GetAwaiter().GetResult()
}

foreach ($image in Get-ChildItem -LiteralPath $Folder -File | Where-Object {
    $_.Extension -in '.jpg', '.jpeg', '.png' -and
    $_.BaseName.EndsWith('.enhanced') -eq $EnhancedOnly.IsPresent -and
    $_.BaseName.EndsWith('.rectified') -eq $RectifiedOnly.IsPresent
}) {
    $file = Wait-OcrOperation ($fileType::GetFileFromPathAsync($image.FullName)) $fileType
    $stream = Wait-OcrOperation ($file.OpenAsync('Read')) $streamType
    try {
        $decoder = Wait-OcrOperation ($decoderType::CreateAsync($stream)) $decoderType
        $scaleX = 1.0
        $scaleY = 1.0
        if ($Upscale) {
            $transform = New-Object Windows.Graphics.Imaging.BitmapTransform
            $limit = [Windows.Media.Ocr.OcrEngine, Windows.Media.Ocr, ContentType=WindowsRuntime]::MaxImageDimension
            $scale = [Math]::Min(2.0, $limit / [double][Math]::Max($decoder.PixelWidth, $decoder.PixelHeight))
            $transform.ScaledWidth = [uint32][Math]::Floor($decoder.PixelWidth * $scale)
            $transform.ScaledHeight = [uint32][Math]::Floor($decoder.PixelHeight * $scale)
            $scaleX = $transform.ScaledWidth / [double]$decoder.PixelWidth
            $scaleY = $transform.ScaledHeight / [double]$decoder.PixelHeight
            $bitmap = Wait-OcrOperation ($decoder.GetSoftwareBitmapAsync(
                'Bgra8', 'Ignore', $transform, 'IgnoreExifOrientation', 'DoNotColorManage'
            )) $bitmapType
        } else {
            $bitmap = Wait-OcrOperation ($decoder.GetSoftwareBitmapAsync()) $bitmapType
        }
        try {
            $result = Wait-OcrOperation ($engine.RecognizeAsync($bitmap)) $resultType
            $lines = @($result.Lines | ForEach-Object {
                [ordered]@{
                    text = $_.Text
                    words = @($_.Words | ForEach-Object {
                        [ordered]@{text=$_.Text; x=$_.BoundingRect.X / $scaleX; y=$_.BoundingRect.Y / $scaleY;
                                   width=$_.BoundingRect.Width / $scaleX; height=$_.BoundingRect.Height / $scaleY}
                    })
                }
            })
            $suffix = if ($RectifiedOnly) { '.verify.ocr.json' }
                      elseif ($Upscale) { '.upscaled.ocr.json' }
                      else { '.ocr.json' }
            [ordered]@{engine='Windows OCR'; language=$engine.RecognizerLanguage.LanguageTag; lines=$lines} |
                ConvertTo-Json -Depth 8 | Set-Content -Encoding UTF8 (Join-Path $Folder ($image.BaseName + $suffix))
            Write-Output "$($image.Name) -> $($lines.Count) lines"
        } finally { $bitmap.Dispose() }
    } finally { $stream.Dispose() }
}
