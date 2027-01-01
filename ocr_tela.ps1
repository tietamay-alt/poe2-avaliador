# Lê o texto de um pedaço da tela (ou de um arquivo de imagem) com o OCR do próprio Windows.
# Uso: ocr_tela.ps1 -X 100 -Y 100 -L 1000 -A 1000      (foto da tela, coordenadas físicas)
#      ocr_tela.ps1 -Arquivo C:\print.png              (lê uma imagem pronta)
# Sai uma linha de texto por linha achada, em UTF-8.
#      ocr_tela.ps1 -Mouse                              (faixa da tela em volta do mouse)
param([int]$X = 0, [int]$Y = 0, [int]$L = 0, [int]$A = 0, [string]$Arquivo = "", [string]$Guardar = "", [switch]$Mouse, [int]$Largura = 1400)
$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [Text.Encoding]::UTF8
Add-Type -AssemblyName System.Drawing
Add-Type -AssemblyName System.Runtime.WindowsRuntime
Add-Type @"
using System; using System.Runtime.InteropServices;
public static class Dpi { [DllImport("user32.dll")] public static extern bool SetProcessDPIAware(); }
"@
[Dpi]::SetProcessDPIAware() | Out-Null

if ($Mouse) {
    # pedaço em volta do mouse, dentro do monitor onde ele está (coordenadas físicas: o processo é DPI-aware)
    Add-Type -AssemblyName System.Windows.Forms
    $p = [Windows.Forms.Cursor]::Position
    $tela = [Windows.Forms.Screen]::FromPoint($p).Bounds
    $L = [Math]::Min($Largura, $tela.Width); $A = $tela.Height
    $X = [Math]::Max($tela.Left, [Math]::Min($p.X - [int]($L / 2), $tela.Right - $L)); $Y = $tela.Top
}
if ($Arquivo) { $orig = [Drawing.Bitmap]::FromFile($Arquivo) }
else {
    $orig = New-Object Drawing.Bitmap $L, $A
    $g = [Drawing.Graphics]::FromImage($orig)
    $g.CopyFromScreen($X, $Y, 0, 0, $orig.Size)
    $g.Dispose()
}
if ($Guardar) { $orig.Save($Guardar, [Drawing.Imaging.ImageFormat]::Png) }      # a foto que não deu certo, para conferir depois
# o texto do jogo é pequeno: ampliar 2x ajuda o OCR (o limite dele é ~2600 px de lado)
$f = [Math]::Min(2.0, 2560.0 / [Math]::Max($orig.Width, $orig.Height))
$big = New-Object Drawing.Bitmap ([int]($orig.Width * $f)), ([int]($orig.Height * $f))
$g = [Drawing.Graphics]::FromImage($big)
$g.InterpolationMode = [Drawing.Drawing2D.InterpolationMode]::HighQualityBicubic
$g.DrawImage($orig, 0, 0, $big.Width, $big.Height)
$g.Dispose(); $orig.Dispose()
$tmp = Join-Path $env:TEMP ("poe2_ocr_" + [guid]::NewGuid().ToString("N") + ".png")
$big.Save($tmp, [Drawing.Imaging.ImageFormat]::Png); $big.Dispose()

$asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
function Esperar($op, $tipo) { $t = $asTask.MakeGenericMethod($tipo).Invoke($null, @($op)); $t.Wait(-1) | Out-Null; $t.Result }
[Windows.Storage.StorageFile, Windows.Storage, ContentType = WindowsRuntime] | Out-Null
[Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType = WindowsRuntime] | Out-Null
[Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics, ContentType = WindowsRuntime] | Out-Null
[Windows.Globalization.Language, Windows.Globalization, ContentType = WindowsRuntime] | Out-Null
try {
    $arq = Esperar ([Windows.Storage.StorageFile]::GetFileFromPathAsync($tmp)) ([Windows.Storage.StorageFile])
    $fluxo = Esperar ($arq.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
    $dec = Esperar ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($fluxo)) ([Windows.Graphics.Imaging.BitmapDecoder])
    $bmp = Esperar ($dec.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
    $en = New-Object Windows.Globalization.Language "en-US"
    if ([Windows.Media.Ocr.OcrEngine]::IsLanguageSupported($en)) { $motor = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($en) }
    else { $motor = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages() }
    $res = Esperar ($motor.RecognizeAsync($bmp)) ([Windows.Media.Ocr.OcrResult])
    $fluxo.Dispose()
    foreach ($linha in $res.Lines) { $linha.Text }
} finally { Remove-Item $tmp -ErrorAction SilentlyContinue }
