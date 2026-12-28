# Konversi DOCX -> PDF via Word COM + render halaman ke PNG (PyMuPDF)
param(
    [string]$Docx = "E:\wsn-praktikum\UAS\dokumen\_test_shapes.docx",
    [string]$Pdf  = ""
)
if ($Pdf -eq "") { $Pdf = [System.IO.Path]::ChangeExtension($Docx, ".pdf") }

$word = New-Object -ComObject Word.Application
$word.Visible = $false
try {
    $doc = $word.Documents.Open($Docx, $false, $true)   # read-only
    $doc.SaveAs([ref]$Pdf, [ref]17)                     # 17 = wdFormatPDF
    $doc.Close($false)
    Write-Host "PDF dibuat: $Pdf"
} finally {
    $word.Quit()
    [System.Runtime.Interopservices.Marshal]::ReleaseComObject($word) | Out-Null
}

python -X utf8 -c @"
import fitz, sys, os
pdf = r'$Pdf'
d = fitz.open(pdf)
print('halaman:', d.page_count)
out = os.path.dirname(pdf)
for i in range(d.page_count):
    p = os.path.join(out, f'_pg{i+1}.png')
    d[i].get_pixmap(dpi=110).save(p)
    print('render:', p)
"@
