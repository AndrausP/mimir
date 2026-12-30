# Mimir: pacote da config global do Claude.
#   mimir.ps1 coletar   ~/.claude -> esta pasta
#   mimir.ps1 instalar  esta pasta -> ~/.claude (guarda copia do que existia)
# Nunca copia credenciais, conversas nem config de projeto.
param(
    [Parameter(Mandatory)][ValidateSet('coletar', 'instalar')][string]$Acao,
    [string]$Claude = (Join-Path $HOME '.claude')
)
$ErrorActionPreference = 'Stop'

$pacote = Join-Path $PSScriptRoot 'claude'
$arquivos = 'CLAUDE.md', 'settings.json', 'settings.local.json'
$pastas = 'rules', 'skills', 'hooks'
$casa = $HOME.Replace('\', '/')

if ($Acao -eq 'coletar') { $origem = $Claude; $destino = $pacote }
else {
    $origem = $pacote; $destino = $Claude
    $copia = Join-Path $Claude ('antes-do-mimir-' + (Get-Date -Format 'yyyyMMdd-HHmmss'))
}
if (-not (Test-Path $origem)) { throw "Origem nao existe: $origem" }
New-Item -ItemType Directory -Force $destino | Out-Null

$itens = @()
foreach ($a in $arquivos) { if (Test-Path (Join-Path $origem $a)) { $itens += $a } }
foreach ($p in $pastas) {
    $raiz = Join-Path $origem $p
    if (-not (Test-Path $raiz)) { continue }
    Get-ChildItem $raiz -Recurse -File |
        Where-Object { $_.FullName -notmatch '\\(synced|__pycache__|\.trash)\\' } |
        ForEach-Object { $itens += $_.FullName.Substring($origem.Length + 1) }
}

foreach ($item in $itens) {
    $de = Join-Path $origem $item
    $para = Join-Path $destino $item
    New-Item -ItemType Directory -Force (Split-Path $para) | Out-Null
    if ($Acao -eq 'instalar' -and (Test-Path $para)) {
        $guardado = Join-Path $copia $item
        New-Item -ItemType Directory -Force (Split-Path $guardado) | Out-Null
        Copy-Item $para $guardado
    }
    if ($item -eq 'settings.json') {
        # caminhos do usuario viram {{HOME}} para valer em outro PC
        $texto = [IO.File]::ReadAllText($de)
        if ($Acao -eq 'coletar') { $texto = $texto.Replace($casa, '{{HOME}}') }
        else { $texto = $texto.Replace('{{HOME}}', $casa) }
        [IO.File]::WriteAllText($para, $texto)
    }
    else { Copy-Item $de $para -Force }
}
"$Acao`: $($itens.Count) arquivos -> $destino"
