# OCR do Windows que fica aberto: lê caminhos de PNG na entrada, responde uma linha JSON por imagem
# [{"t":"texto da linha","x0":..,"y0":..,"x1":..,"y1":..}, ...]
$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [Text.Encoding]::UTF8
[Console]::InputEncoding = [Text.Encoding]::UTF8
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType = WindowsRuntime]
$null = [Windows.Storage.StorageFile, Windows.Storage, ContentType = WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics, ContentType = WindowsRuntime]
$null = [Windows.Globalization.Language, Windows.Globalization, ContentType = WindowsRuntime]
$asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
function Esperar($op, $t) { $task = $asTask.MakeGenericMethod($t).Invoke($null, @($op)); $task.Wait(-1) | Out-Null; $task.Result }
$motor = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage((New-Object Windows.Globalization.Language "en-US"))
if (-not $motor) { $motor = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages() }
while ($true) {
    $arq = [Console]::In.ReadLine()
    if ($null -eq $arq) { break }
    $out = @()
    try {
        $f = Esperar ([Windows.Storage.StorageFile]::GetFileFromPathAsync($arq.Trim().Replace("/", "\"))) ([Windows.Storage.StorageFile])
        $fl = Esperar ($f.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
        $dec = Esperar ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($fl)) ([Windows.Graphics.Imaging.BitmapDecoder])
        $sb = Esperar ($dec.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
        $r = Esperar ($motor.RecognizeAsync($sb)) ([Windows.Media.Ocr.OcrResult]); $fl.Dispose()
        foreach ($ln in $r.Lines) {
            $x0 = 99999; $y0 = 99999; $x1 = 0; $y1 = 0
            foreach ($w in $ln.Words) { $b = $w.BoundingRect; $x0 = [Math]::Min($x0, $b.X); $y0 = [Math]::Min($y0, $b.Y); $x1 = [Math]::Max($x1, $b.X + $b.Width); $y1 = [Math]::Max($y1, $b.Y + $b.Height) }
            $out += [pscustomobject]@{ t = $ln.Text; x0 = [int]$x0; y0 = [int]$y0; x1 = [int]$x1; y1 = [int]$y1 }
        }
    } catch { [Console]::Error.WriteLine($_.Exception.Message) }
    [Console]::Out.WriteLine((ConvertTo-Json @($out) -Compress -Depth 3))
    [Console]::Out.Flush()
}
