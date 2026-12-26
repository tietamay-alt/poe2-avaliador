# Reconhece as moedas do inventário (e da aba do baú, se aberta) pelo ÍCONE e lê a quantidade pelo OCR do Windows.
# Uso: inventario.ps1 -Icones <pasta de png> [-Arquivo print.png]
# Sai JSON: [{"area":"inv","col":0,"lin":0,"cand":"chaos:22.1|greater-chaos-orb:22.1|...","faixa":"0101...","romano":"XIII"}, ...]
param([string]$Icones, [string]$Arquivo = "", [string]$Moldes = "", [switch]$Ritual)
$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [Text.Encoding]::UTF8
Add-Type -AssemblyName System.Drawing
Add-Type -AssemblyName System.Runtime.WindowsRuntime
Add-Type -ReferencedAssemblies System.Drawing @"
using System; using System.Drawing; using System.Drawing.Imaging; using System.Collections.Generic;
using System.Runtime.InteropServices;
public static class Inv {
    [DllImport("user32.dll")] public static extern bool SetProcessDPIAware();
    const int N = 16;                       // amostras por lado
    public class Ic { public string Id; public byte[] Px; public int W, H; public bool Molde; }
    public static List<Ic> Lista = new List<Ic>();
    static byte[] Bytes(Bitmap b, out int w, out int h) {
        w = b.Width; h = b.Height;
        var d = b.LockBits(new Rectangle(0, 0, w, h), ImageLockMode.ReadOnly, PixelFormat.Format32bppArgb);
        var px = new byte[w * h * 4]; Marshal.Copy(d.Scan0, px, 0, px.Length); b.UnlockBits(d); return px;
    }
    public static void Carregar(string pasta, bool molde) {
        if (!System.IO.Directory.Exists(pasta)) return;
        foreach (var f in System.IO.Directory.GetFiles(pasta, "*.png")) {
            try { using (var b = new Bitmap(f)) { int w, h; var px = Bytes(b, out w, out h);
                Lista.Add(new Ic { Id = System.IO.Path.GetFileNameWithoutExtension(f), Px = px, W = w, H = h, Molde = molde }); } } catch { }
        }
    }
    // máscara: tira o canto de cima à esquerda (número da pilha) e a faixa de baixo (algarismo romano)
    static bool Usa(int i, int j) { if (j >= N - 3) return false; if (i < N * 0.5 && j < N * 0.38) return false; return true; }
    // amostra média de um quadrado da imagem (com alfa sobre o fundo)
    static void Amostra(byte[] px, int w, int x0, int y0, int x1, int y1, double[] fundo, double[] o) {
        double r = 0, g = 0, b = 0; int n = 0;
        for (int y = y0; y < y1; y++) for (int x = x0; x < x1; x++) {
            int k = (y * w + x) * 4; double a = px[k + 3] / 255.0;
            if (Cinza) { double l = 0.114 * px[k] + 0.587 * px[k + 1] + 0.299 * px[k + 2];
                b += l * a + fundo[2] * (1 - a); g += l * a + fundo[1] * (1 - a); r += l * a + fundo[0] * (1 - a); n++; continue; }
            b += px[k] * a + fundo[2] * (1 - a); g += px[k + 1] * a + fundo[1] * (1 - a); r += px[k + 2] * a + fundo[0] * (1 - a); n++;
        }
        if (n == 0) n = 1; o[0] = r / n; o[1] = g / n; o[2] = b / n;
    }
    static double[,,] Desc(byte[] px, int w, int x, int y, int lado, double[] fundo) {
        var d = new double[N, N, 3]; var o = new double[3];
        for (int j = 0; j < N; j++) for (int i = 0; i < N; i++) {
            int x0 = x + i * lado / N, x1 = x + (i + 1) * lado / N, y0 = y + j * lado / N, y1 = y + (j + 1) * lado / N;
            Amostra(px, w, x0, y0, Math.Max(x1, x0 + 1), Math.Max(y1, y0 + 1), fundo, o);
            d[i, j, 0] = o[0]; d[i, j, 1] = o[1]; d[i, j, 2] = o[2];
        }
        return d;
    }
    // item de várias casas (anel, luva...): a beirada da casa não é o fundo escuro, o desenho continua para a vizinha
    // item de várias casas: na divisa com a vizinha não aparece a linha da grade (escura e azulada)
    public static double Gx, Gy, Gp;
    // Ritual: linhas da grade douradas (não azuis) e item sem Tribute que chega desenhado em CINZA
    static bool Rit = false, Cinza = false;
    static bool EhCinza(byte[] px, int w, int x, int y, int lado) {
        double s = 0; int n = 0;
        for (int j = lado / 4; j < lado; j++) for (int i = 0; i < lado; i++) { int k = ((y + j) * w + x + i) * 4;
            int mx = Math.Max(px[k], Math.Max(px[k + 1], px[k + 2])), mn = Math.Min(px[k], Math.Min(px[k + 1], px[k + 2]));
            if (mx > 90) { s += mx - mn; n++; } }
        return n > 0 && s / n < 14;
    }
    static bool Grande(byte[] px, int w, int cx, int cy, int p, int col, int lin, int cols, int lins) {
        Func<int, int, bool> grade = (xx, yy) => { int k = (yy * w + xx) * 4; int B = px[k], G = px[k + 1], R = px[k + 2]; return R + G + B < 170 && B >= R; };
        for (int e = 0; e < 4; e++) {
            if ((e == 0 && col == cols - 1) || (e == 1 && col == 0) || (e == 2 && lin == lins - 1) || (e == 3 && lin == 0)) continue;
            double melhor = 0;
            for (int d = -2; d <= 1; d++) {
                int n = 0, ok = 0;
                for (int t = (int)(Gp * 0.15); t < (int)(Gp * 0.85); t++) {
                    int xx, yy;
                    if (e < 2) { xx = (int)Math.Round(Gx + (col + (e == 0 ? 1 : 0)) * Gp) + d; yy = (int)(Gy + lin * Gp) + t; }
                    else { yy = (int)Math.Round(Gy + (lin + (e == 2 ? 1 : 0)) * Gp) + d; xx = (int)(Gx + col * Gp) + t; }
                    if (grade(xx, yy)) ok++; n++;
                }
                melhor = Math.Max(melhor, ok / (double)n);
            }
            if (melhor < 0.5) return true;
        }
        return false;
    }
    // pedaços da casa para o OCR: só o branco do texto vira preto no papel branco, ampliado
    // pedaços da casa para o OCR, lado a lado numa grade: só o branco do texto vira preto no papel branco, ampliado.
    // r = {x, y, l, a, (saída) x0, (saída) y0}
    public static Bitmap Recortes(Bitmap tela, List<int[]> rs, int f, int porLinha) {
        int L = 0, A = 0; foreach (var r in rs) { L = Math.Max(L, r[2]); A = Math.Max(A, r[3]); }
        int cw = L * f + 60, ch = A * f + 50, lin = (rs.Count + porLinha - 1) / porLinha;
        var o = new Bitmap(Math.Max(1, Math.Min(rs.Count, porLinha) * cw + 40), Math.Max(1, lin * ch + 40));
        using (var g = Graphics.FromImage(o)) { g.Clear(Color.White); }
        for (int n = 0; n < rs.Count; n++) {
            var r = rs[n]; int ox = 20 + (n % porLinha) * cw, oy = 20 + (n / porLinha) * ch;
            for (int y = 0; y < r[3]; y++) for (int x = 0; x < r[2]; x++) {
                var c = tela.GetPixel(r[0] + x, r[1] + y);
                bool txt = c.R > 165 && c.G > 165 && c.B > 165 && Math.Max(c.R, Math.Max(c.G, c.B)) - Math.Min(c.R, Math.Min(c.G, c.B)) < 50;
                if (!txt) continue;
                for (int j = 0; j < f; j++) for (int i = 0; i < f; i++) o.SetPixel(ox + x * f + i, oy + y * f + j, Color.Black);
            }
            r[4] = ox; r[5] = oy;
        }
        return o;
    }
    // faixa do número da pilha (34x13 a partir de +3,+4 da casa): 1 = pixel branco do texto
    static string Faixa(byte[] px, int w, int cx, int cy, int corte) {
        var sb = new System.Text.StringBuilder();
        for (int y = 0; y < 13; y++) for (int x = 0; x < 34; x++) {
            int k = ((cy + 4 + y) * w + cx + 3 + x) * 4; int b = px[k], g = px[k + 1], r = px[k + 2];
            int mx = Math.Max(r, Math.Max(g, b)), mn = Math.Min(r, Math.Min(g, b));
            sb.Append(mn > corte && mx - mn < 60 ? '1' : '0');
        }
        return sb.ToString();
    }
    static double[] Normal(double[,,] d) {
        var v = new List<double>(); var m = new double[3];
        for (int j = 0; j < N; j++) for (int i = 0; i < N; i++) if (Usa(i, j)) for (int c = 0; c < 3; c++) m[c] += d[i, j, c];
        int n = 0; for (int j = 0; j < N; j++) for (int i = 0; i < N; i++) if (Usa(i, j)) n++;
        for (int c = 0; c < 3; c++) m[c] /= n;
        for (int j = 0; j < N; j++) for (int i = 0; i < N; i++) if (Usa(i, j)) for (int c = 0; c < 3; c++) v.Add(d[i, j, c] - m[c]);
        double sd = 0; foreach (var x in v) sd += x * x; sd = Math.Sqrt(sd / v.Count) + 1e-6;
        var o = new double[v.Count]; for (int q = 0; q < o.Length; q++) o[q] = v[q] / sd; return o;
    }
    // faixa do algarismo romano (43x17 a partir de +8,+34 da casa)
    static string FaixaR(byte[] px, int w, int cx, int cy) {
        var sb = new System.Text.StringBuilder();
        for (int y = 0; y < 17; y++) for (int x = 0; x < 43; x++) {
            int k = ((cy + 34 + y) * w + cx + 8 + x) * 4; int b = px[k], g = px[k + 1], r = px[k + 2];
            int mx = Math.Max(r, Math.Max(g, b)), mn = Math.Min(r, Math.Min(g, b));
            sb.Append(mn > 150 && mx - mn < 70 ? '1' : '0');
        }
        return sb.ToString();
    }
    // uma área em grade: devolve "col;lin;id;dist;id2;dist2" de cada casa não vazia
    public static List<string> Grade(Bitmap tela, string area, double gx, double gy, double passo, int cols, int lins) {
        int w, h; var px = Bytes(tela, out w, out h); var res = new List<string>(); Gx = gx; Gy = gy; Gp = passo; Rit = area == "rit"; Cinza = false;
        var cache = new Dictionary<string, double[,,]>();
        for (int lin = 0; lin < lins; lin++) for (int col = 0; col < cols; col++) {
            int x = (int)Math.Round(gx + col * passo) + 3, y = (int)Math.Round(gy + lin * passo) + 3, lado = (int)passo - 6;
            if (x + lado > w || y + lado > h) continue;
            // fundo da casa: os cantos de baixo e de cima à direita
            var f = new double[3]; var t = new double[3]; int[][] cs = { new[]{x + lado - 3, y}, new[]{x + lado - 3, y + lado - 3}, new[]{x, y + lado - 3} };
            foreach (var c in cs) { Amostra(px, w, c[0], c[1], c[0] + 3, c[1] + 3, new double[]{0,0,0}, t); f[0] += t[0] / 3; f[1] += t[1] / 3; f[2] += t[2] / 3; }
            var dc = Desc(px, w, x, y, lado, f);
            // casa vazia: quase sem variação
            double m = 0, v = 0, nn = 0;
            for (int j = 0; j < N; j++) for (int i = 0; i < N; i++) { double l = dc[i, j, 0] + dc[i, j, 1] + dc[i, j, 2]; m += l; v += l * l; nn++; }
            m /= nn; v = v / nn - m * m; if (v < 200) continue;
            if (!Rit && Grande(px, w, x - 3, y - 3, (int)passo, col, lin, cols, lins)) continue;
            // semelhança = correlação das cores (sem o brilho/contraste), fora o canto do número e a faixa de baixo
            var vc = Normal(dc); var top = new List<KeyValuePair<double, string>>(); var topL = new List<KeyValuePair<double, string>>();
            var topM = new List<KeyValuePair<double, string>>();
            bool cz = Rit && EhCinza(px, w, x, y, lado);
            foreach (var ic in Lista) {
                if (cz && ic.Molde) continue;
                Cinza = cz;
                var di = ic.Molde ? Desc(ic.Px, ic.W, 3, 3, ic.W - 6, f) : Desc(ic.Px, ic.W, 0, 0, Math.Min(ic.W, ic.H), f); var vi = Normal(di);
                Cinza = false;
                double r = 0; for (int q = 0; q < vc.Length; q++) r += vc[q] * vi[q];
                if (ic.Molde) { topM.Add(new KeyValuePair<double, string>(1 - r / vc.Length, ic.Id)); continue; }
                top.Add(new KeyValuePair<double, string>(1 - r / vc.Length, ic.Id));
                // 2ª opinião: diferença direta das cores (pega o que a correlação confunde)
                double s1 = 0; int k1 = 0;
                for (int j = 0; j < N; j++) for (int i = 0; i < N; i++) { if (!Usa(i, j)) continue;
                    s1 += Math.Abs(di[i, j, 0] - dc[i, j, 0]) + Math.Abs(di[i, j, 1] - dc[i, j, 1]) + Math.Abs(di[i, j, 2] - dc[i, j, 2]); k1++; }
                topL.Add(new KeyValuePair<double, string>(s1 / (k1 * 3), ic.Id));
            }
            topL.Sort((p1, p2) => p1.Key.CompareTo(p2.Key));
            top.Sort((p1, p2) => p1.Key.CompareTo(p2.Key));
            var cand = new System.Text.StringBuilder();
            for (int q = 0; q < Math.Min(8, top.Count); q++) cand.Append((q > 0 ? "|" : "") + top[q].Value + ":" + (top[q].Key * 100).ToString("0.0", System.Globalization.CultureInfo.InvariantCulture));
            var candL = new System.Text.StringBuilder();
            for (int q = 0; q < Math.Min(8, topL.Count); q++) candL.Append((q > 0 ? "|" : "") + topL[q].Value + ":" + topL[q].Key.ToString("0.0", System.Globalization.CultureInfo.InvariantCulture));
            topM.Sort((p1, p2) => p1.Key.CompareTo(p2.Key));
            var candM = new System.Text.StringBuilder();
            for (int q = 0; q < Math.Min(3, topM.Count); q++) candM.Append((q > 0 ? "|" : "") + topM[q].Value + ":" + (topM[q].Key * 100).ToString("0.0", System.Globalization.CultureInfo.InvariantCulture));
            res.Add(area + ";" + col + ";" + lin + ";" + cand + ";" + Faixa(px, w, x - 3, y - 3, cz ? 125 : 160) + ";" + candL + ";" + candM + ";" + FaixaR(px, w, x - 3, y - 3) + ";" + (cz ? "1" : "0"));
        }
        return res;
    }
}
"@
[Inv]::SetProcessDPIAware() | Out-Null
[Inv]::Carregar($Icones, $false); if ($Moldes) { [Inv]::Carregar($Moldes, $true) }

if ($Arquivo) { $tela = [Drawing.Bitmap]::FromFile($Arquivo) }
else {
    $tela = New-Object Drawing.Bitmap 1920, 1080
    $g = [Drawing.Graphics]::FromImage($tela); $g.CopyFromScreen(0, 0, 0, 0, $tela.Size); $g.Dispose()
}

# ---- OCR: lê os números (pilhas) e o título 'Stash'
$asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
function Esperar($op, $tipo) { $t = $asTask.MakeGenericMethod($tipo).Invoke($null, @($op)); $t.Wait(-1) | Out-Null; $t.Result }
[Windows.Storage.StorageFile, Windows.Storage, ContentType = WindowsRuntime] | Out-Null
[Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType = WindowsRuntime] | Out-Null
[Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics, ContentType = WindowsRuntime] | Out-Null
[Windows.Globalization.Language, Windows.Globalization, ContentType = WindowsRuntime] | Out-Null
$en = New-Object Windows.Globalization.Language "en-US"
if ([Windows.Media.Ocr.OcrEngine]::IsLanguageSupported($en)) { $motor = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($en) }
else { $motor = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages() }
function Ocr($x, $y, $l, $a, $f) {
    $big = New-Object Drawing.Bitmap ([int]($l * $f)), ([int]($a * $f))
    $g = [Drawing.Graphics]::FromImage($big); $g.InterpolationMode = [Drawing.Drawing2D.InterpolationMode]::HighQualityBicubic
    $g.DrawImage($tela, (New-Object Drawing.Rectangle 0, 0, $big.Width, $big.Height), (New-Object Drawing.Rectangle $x, $y, $l, $a), [Drawing.GraphicsUnit]::Pixel); $g.Dispose()
    $tmp = Join-Path $env:TEMP ("poe2_inv_" + [guid]::NewGuid().ToString("N") + ".png")
    $big.Save($tmp, [Drawing.Imaging.ImageFormat]::Png); $big.Dispose()
    try {
        $arq = Esperar ([Windows.Storage.StorageFile]::GetFileFromPathAsync($tmp)) ([Windows.Storage.StorageFile])
        $fl = Esperar ($arq.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
        $dec = Esperar ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($fl)) ([Windows.Graphics.Imaging.BitmapDecoder])
        $bmp = Esperar ($dec.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
        $r = Esperar ($motor.RecognizeAsync($bmp)) ([Windows.Media.Ocr.OcrResult]); $fl.Dispose()
        $out = @()
        foreach ($ln in $r.Lines) { foreach ($w in $ln.Words) {
            $out += [pscustomobject]@{ t = $w.Text; x = $x + $w.BoundingRect.X / $f; y = $y + $w.BoundingRect.Y / $f } } }
        $out
    } finally { Remove-Item $tmp -ErrorAction SilentlyContinue }
}

# grades medidas na tela 1920x1080 (09/12): inventário 12x5, aba do baú 12x12
if ($Ritual) { $areas = @(@{ n = "rit"; x = 306.6; y = 266.4; p = 52.63; c = 12; l = 10 }) } else {   # favores do Ritual (25/12)
$areas = @(@{ n = "inv"; x = 1270.0; y = 588.0; p = 52.75; c = 12; l = 5 })
$titulo = (Ocr 150 30 300 60 2 | ForEach-Object { $_.t }) -join " "
if ($titulo -match "(?i)stash") { $areas += @{ n = "bau"; x = 17.0; y = 127.0; p = 52.15; c = 12; l = 12 } }
}

function OcrImg($bmp) {
    $tmp = Join-Path $env:TEMP ("poe2_inv_" + [guid]::NewGuid().ToString("N") + ".png")
    $bmp.Save($tmp, [Drawing.Imaging.ImageFormat]::Png); if ($env:INV_DEBUG) { Copy-Item $tmp (Join-Path $env:INV_DEBUG ("ocr_" + [guid]::NewGuid().ToString("N").Substring(0,6) + ".png")) }
    try {
        $arq = Esperar ([Windows.Storage.StorageFile]::GetFileFromPathAsync($tmp)) ([Windows.Storage.StorageFile])
        $fl = Esperar ($arq.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
        $dec = Esperar ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($fl)) ([Windows.Graphics.Imaging.BitmapDecoder])
        $sb = Esperar ($dec.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
        $r = Esperar ($motor.RecognizeAsync($sb)) ([Windows.Media.Ocr.OcrResult]); $fl.Dispose()
        $out = @()
        foreach ($ln in $r.Lines) { foreach ($w in $ln.Words) {
            $out += [pscustomobject]@{ t = $w.Text; x = $w.BoundingRect.X + $w.BoundingRect.Width / 2; y = $w.BoundingRect.Y + $w.BoundingRect.Height / 2 } } }
        $out
    } finally { Remove-Item $tmp -ErrorAction SilentlyContinue }
}
function Ler($rs, $f) {
    # lado a lado, em lotes (o OCR do Windows não aceita mais de ~2600 px de lado)
    $mapa = @{}; if ($rs.Count -eq 0) { return $mapa }
    $L = ($rs | ForEach-Object { $_[2] } | Measure-Object -Maximum).Maximum; $A = ($rs | ForEach-Object { $_[3] } | Measure-Object -Maximum).Maximum
    $porLinha = [Math]::Max(1, [Math]::Floor(2400 / ($L * $f + 60))); $porLote = $porLinha * [Math]::Max(1, [Math]::Floor(2400 / ($A * $f + 50)))
    for ($i0 = 0; $i0 -lt $rs.Count; $i0 += $porLote) {
        $lista = New-Object 'System.Collections.Generic.List[int[]]'
        for ($k = $i0; $k -lt [Math]::Min($rs.Count, $i0 + $porLote); $k++) { $lista.Add($rs[$k]) }
        $img = [Inv]::Recortes($tela, $lista, $f, $porLinha); $txt = @(OcrImg $img); $img.Dispose()
        for ($i = 0; $i -lt $lista.Count; $i++) {
            $x0 = $lista[$i][4]; $y0 = $lista[$i][5]; $x1 = $x0 + $lista[$i][2] * $f + 40; $y1 = $y0 + $lista[$i][3] * $f + 30
            $mapa[$i0 + $i] = (($txt | Where-Object { $_.x -ge $x0 - 20 -and $_.x -lt $x1 -and $_.y -ge $y0 - 20 -and $_.y -lt $y1 } | ForEach-Object { $_.t }) -join " ").Trim()
        }
    }
    $mapa
}
$saida = @()
foreach ($a in $areas) {
    $linhas = @([Inv]::Grade($tela, $a.n, $a.x, $a.y, $a.p, $a.c, $a.l))
    for ($i = 0; $i -lt $linhas.Count; $i++) {
        $p = $linhas[$i].Split(";")
        $saida += [pscustomobject]@{ area = $p[0]; col = [int]$p[1]; lin = [int]$p[2]; cand = $p[3]; faixa = $p[4]; candL = $p[5]; candM = $p[6]; faixaR = $p[7]; cinza = $p[8] -eq "1" }
    }
}
$tela.Dispose()
ConvertTo-Json @($saida) -Compress
