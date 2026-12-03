<#
.SYNOPSIS
    Installa, aggiorna o disinstalla ClaudeCAD su Windows.

.DESCRIPTION
    Esegue in ordine, cambiando solo cio' che serve (si puo' rilanciare):
      1. controlli: cartella del progetto, FreeCAD 1.1 e/o 26.3, Python 3.10+
      2. chiusura dei server MCP 'claudecad' rimasti attivi
      3. junction dell'addon nella cartella Mod di ogni versione di FreeCAD trovata
      4. ambiente Python del server MCP (venv + pip install -e)
      5. cartella di lavoro e regole di lavoro (CLAUDE.md)
      6. registrazione del server nell'app Claude (claude_desktop_config.json)
      7. registrazione del server in Claude Code (claude mcp add -s user)
      8. test automatici con il FreeCADCmd di ogni versione (con -GuiTests anche dentro la GUI)

.PARAMETER DryRun
    Mostra cosa farebbe, senza modificare nulla.
.PARAMETER Uninstall
    Rimuove junction e registrazioni; non tocca modelli, cartella di lavoro e venv.
.PARAMETER FreeCADCmd
    Usa solo questo FreeCADCmd invece di cercare tutte le installazioni.
.PARAMETER GuiTests
    Esegue anche i test dentro la GUI di FreeCAD (viste esplose, PDF, screenshot), per
    ogni versione: circa 10 minuti ciascuna, FreeCAD deve essere chiuso.
.PARAMETER Force
    Se al posto della junction c'e' una cartella vera, la rinomina in .bak invece di fermarsi.

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File C:\dev\claude-cad\install.ps1 -DryRun
.EXAMPLE
    powershell -ExecutionPolicy Bypass -File C:\dev\claude-cad\install.ps1
#>
[CmdletBinding()]
param(
    [string]$Workspace = "C:\dev\cad-progetti",
    [string]$FreeCADCmd = "",
    [switch]$DryRun,
    [switch]$Uninstall,
    [switch]$Force,
    [switch]$SkipTests,
    [switch]$GuiTests,
    [switch]$SkipDesktop,
    [switch]$SkipClaudeCode
)

# "Continue": in Windows PowerShell 5.1 con "Stop" i messaggi dei programmi esterni
# sull'output di errore diventano errori fatali. I fallimenti si controllano con
# $LASTEXITCODE e con -ErrorAction Stop sui cmdlet critici.
$ErrorActionPreference = "Continue"
$Repo = Split-Path -Parent $MyInvocation.MyCommand.Path
$Addon = Join-Path $Repo "addon\ClaudeCAD"
$McpDir = Join-Path $Repo "mcp_server"
$VenvPy = Join-Path $McpDir ".venv\Scripts\python.exe"
$Server = Join-Path $McpDir "claudecad_mcp.py"
$ConfigTool = Join-Path $Repo "tools\claude_config.py"
$Rules = Join-Path $Repo "docs\REGOLE_LAVORO.md"
$script:Warnings = New-Object System.Collections.Generic.List[string]

function Step([string]$t) { Write-Host ""; Write-Host "== $t" -ForegroundColor Cyan }
function Ok([string]$t) { Write-Host "   OK  $t" -ForegroundColor Green }
function Info([string]$t) { Write-Host "   ..  $t" }
function Warn([string]$t) { Write-Host "   !!  $t" -ForegroundColor Yellow; $script:Warnings.Add($t) }
function Fail([string]$t) { Write-Host "   XX  $t" -ForegroundColor Red; exit 1 }
function Act([string]$desc, [scriptblock]$action) {
    if ($DryRun) { Info "[prova] $desc" } else { Info $desc; & $action }
}
function Run-Native([string]$exe, [object[]]$argv) {
    # Esegue un programma esterno e restituisce $true solo se e' partito ed e' uscito con 0.
    # ($LASTEXITCODE da solo non basta: un comando inesistente non lo aggiorna.)
    $global:LASTEXITCODE = 0
    & $exe @argv | Out-Host
    return ($? -and $LASTEXITCODE -eq 0)
}
function Same-Path([string]$a, [string]$b) {
    return ([IO.Path]::GetFullPath($a).TrimEnd('\') -ieq [IO.Path]::GetFullPath($b).TrimEnd('\'))
}

Write-Host "ClaudeCAD - installazione" -ForegroundColor Cyan
Write-Host "Progetto: $Repo"
if ($DryRun) { Write-Host "MODALITA' DI PROVA: nessuna modifica verra' fatta" -ForegroundColor Yellow }

# ------------------------------------------------------------------ 1. controlli
Step "1. Controlli"
foreach ($p in @($Addon, (Join-Path $Addon "InitGui.py"), $Server, $ConfigTool, $Rules)) {
    if (-not (Test-Path $p)) { Fail "manca ${p}: lancia lo script dalla cartella del progetto claude-cad" }
}
$verAddon = (Select-String -Path (Join-Path $Addon "claudecad_ops.py") -Pattern '^VERSION = "(.+)"').Matches[0].Groups[1].Value
$verServer = (Select-String -Path $Server -Pattern '^VERSION = "(.+)"').Matches[0].Groups[1].Value
if ($verAddon -ne $verServer) { Fail "versioni incoerenti nel progetto: addon $verAddon, server $verServer" }
Ok "progetto ClaudeCAD $verAddon"

# FreeCAD: tutte le installazioni (1.1 e 26.3 possono convivere)
$Supported = @("1.1", "26.3")
$roots = @($env:ProgramFiles, ${env:ProgramFiles(x86)}, (Join-Path $env:LOCALAPPDATA "Programs"))
$cands = @()
if ($FreeCADCmd) { $cands = @($FreeCADCmd) }
else {
    foreach ($root in $roots) {
        if ($root -and (Test-Path $root)) {
            $cands += Get-ChildItem -Path $root -Directory -Filter "FreeCAD*" -ErrorAction SilentlyContinue |
                ForEach-Object { Join-Path $_.FullName "bin\FreeCADCmd.exe" } | Where-Object { Test-Path $_ }
        }
    }
}
$cands = @($cands | Where-Object { $_ -and (Test-Path $_) } | ForEach-Object { [IO.Path]::GetFullPath($_) } | Select-Object -Unique)
if ($cands.Count -eq 0) {
    # diagnostica: cosa e' stato controllato e cosa c'era
    foreach ($root in $roots) {
        if (-not $root) { continue }
        if (-not (Test-Path $root)) { Info "cercato in $root (cartella inesistente)"; continue }
        $dirs = @(Get-ChildItem -Path $root -Directory -Filter "FreeCAD*" -ErrorAction SilentlyContinue)
        if ($dirs.Count -eq 0) { Info "cercato in ${root}: nessuna cartella FreeCAD*" }
        foreach ($d in $dirs) {
            $p = Join-Path $d.FullName "bin\FreeCADCmd.exe"
            Info "cercato $p -> $(Test-Path $p)"
        }
    }
    Fail "FreeCADCmd.exe non trovato: indicane il percorso con -FreeCADCmd 'C:\...\bin\FreeCADCmd.exe'"
}
$probe = Join-Path $env:TEMP "claudecad_probe.py"
@"
import os, FreeCAD
print('CCAD_VER=' + '.'.join(FreeCAD.Version()[:3]))
print('CCAD_BUILD=' + str(FreeCAD.Version()[3]).split()[0])
print('CCAD_MOD=' + os.path.join(FreeCAD.getUserAppDataDir(), 'Mod'))
import sys
sys.stdout.flush()
os._exit(0)
"@ | Set-Content -Path $probe -Encoding ASCII
$Installs = @()
$others = @()
foreach ($c in $cands) {
    $out = & $c $probe 2>&1 | Out-String
    $v = ([regex]::Match($out, "CCAD_VER=(\S+)")).Groups[1].Value
    $bld = ([regex]::Match($out, "CCAD_BUILD=(\S*)")).Groups[1].Value
    $m = ([regex]::Match($out, "CCAD_MOD=(.+)")).Groups[1].Value.Trim()
    if (-not $v -or -not $m) { Warn "non riesco a interrogare $c (versione o cartella Mod mancanti)"; continue }
    $inst = [pscustomobject]@{ Cmd = $c; Gui = (Join-Path (Split-Path $c) "freecad.exe"); Ver = $v; Build = $bld; Mod = $m }
    $major = ($v -split "\.")[0..1] -join "."
    if ($Supported -contains $major) { $Installs += $inst } else { $others += $inst }
}
Remove-Item $probe -ErrorAction SilentlyContinue
foreach ($i in $others) { Warn "FreeCAD $($i.Ver) ($($i.Cmd)): versione non provata con ClaudeCAD, la salto" }
if ($Installs.Count -eq 0) {
    if ($others.Count -gt 0) {
        Warn "nessuna versione provata (1.1, 26.3): uso comunque FreeCAD $($others[0].Ver)"
        $Installs = @($others[0])
    } else { Fail "nessun FreeCAD interrogabile" }
}
foreach ($i in $Installs) {
    $tag = if ($i.Build -match "RC|rc") { " $($i.Build)" } else { "" }
    Ok "FreeCAD $($i.Ver)$tag ($($i.Cmd))"
    Ok "   cartella Mod: $($i.Mod)"
}
$ModDirs = @($Installs | ForEach-Object { $_.Mod } | Select-Object -Unique)
if ($Installs.Count -gt 1) {
    Info "piu' versioni installate: aprine una sola alla volta (l'addon usa la porta 9877)"
}

# Python
$SysPy = $null
if (Get-Command py -ErrorAction SilentlyContinue) {
    $v = & py -3 -c "import sys;print('%d.%d' % sys.version_info[:2])" 2>$null
    if ($v -and ([version]$v -ge [version]"3.10")) { $SysPy = @("py", "-3"); Ok "Python $v (py -3)" }
}
if (-not $SysPy -and (Get-Command python -ErrorAction SilentlyContinue)) {
    $v = & python -c "import sys;print('%d.%d' % sys.version_info[:2])" 2>$null
    if ($v -and ([version]$v -ge [version]"3.10")) { $SysPy = @("python"); Ok "Python $v (python)" }
}
if (-not $SysPy -and -not $Uninstall) { Fail "serve Python 3.10 o successivo: winget install Python.Python.3.12" }

# ------------------------------------------------------------------ 2. server vecchi
Step "2. Server MCP 'claudecad' attivi"
$procs = @(Get-CimInstance Win32_Process -Filter "Name like 'python%'" |
    Where-Object { $_.CommandLine -like "*claudecad_mcp*" })
if ($procs.Count -eq 0) { Ok "nessuno" }
foreach ($p in $procs) {
    Act "chiudo il processo $($p.ProcessId) avviato $($p.CreationDate)" { Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue }
}
if (Get-Process -Name FreeCAD -ErrorAction SilentlyContinue) {
    Warn "FreeCAD e' aperto: chiudilo e riaprilo dopo l'installazione (carica l'addon solo all'avvio)"
}
$desktopRunning = @(Get-Process -ErrorAction SilentlyContinue | Where-Object {
    $_.Path -and ($_.Path -like "*WindowsApps*Claude*" -or $_.Path -like "*AnthropicClaude*")
}).Count -gt 0

# ------------------------------------------------------------------ 3. junction
Step "3. Addon nella cartella Mod di FreeCAD"
foreach ($ModDir in $ModDirs) {
$Link = Join-Path $ModDir "ClaudeCAD"
$item = Get-Item -LiteralPath $Link -Force -ErrorAction SilentlyContinue
$isLink = $item -and ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)
if ($Uninstall) {
    if ($isLink) { Act "rimuovo la junction $Link" { cmd /c rmdir "$Link" | Out-Null } }
    elseif ($item) { Warn "$Link e' una cartella vera: non la tocco" }
    else { Ok "nessuna junction da rimuovere in $ModDir" }
} else {
    if (-not (Test-Path $ModDir)) { Act "creo $ModDir" { New-Item -ItemType Directory -Force -Path $ModDir -ErrorAction Stop | Out-Null } }
    if ($isLink) {
        $target = @($item.Target)[0]
        if ($target -and (Same-Path $target $Addon)) { Ok "junction gia' corretta: $Link" }
        else {
            Act "la junction $Link punta a '$target': la ricreo verso $Addon" {
                cmd /c rmdir "$Link" | Out-Null
                New-Item -ItemType Junction -Path $Link -Target $Addon -ErrorAction Stop | Out-Null
            }
        }
    } elseif ($item) {
        if (-not $Force) { Fail "$Link e' una cartella vera, non una junction (per esempio copiata dalla migrazione della configurazione di FreeCAD). Rinominala a mano o rilancia con -Force" }
        $bak = "$Link.bak-" + (Get-Date -Format "yyyyMMdd-HHmmss")
        Act "rinomino la cartella esistente in $bak e creo la junction" {
            Rename-Item -LiteralPath $Link -NewName (Split-Path $bak -Leaf) -ErrorAction Stop
            New-Item -ItemType Junction -Path $Link -Target $Addon -ErrorAction Stop | Out-Null
        }
    } else {
        Act "creo la junction $Link -> $Addon" { New-Item -ItemType Junction -Path $Link -Target $Addon -ErrorAction Stop | Out-Null }
    }
}
}

# ------------------------------------------------------------------ 4. venv
if (-not $Uninstall) {
    Step "4. Ambiente Python del server MCP"
    if (Test-Path $VenvPy) { Ok "venv presente" }
    else {
        Act "creo il venv in $McpDir\.venv" {
            $rest = @($SysPy | Select-Object -Skip 1)
            if (-not (Run-Native $SysPy[0] ($rest + @("-m", "venv", (Join-Path $McpDir ".venv"))))) {
                Fail "creazione del venv non riuscita"
            }
        }
    }
    Act "installo/aggiorno il pacchetto del server (pip install -e)" {
        if (-not (Run-Native $VenvPy @("-m", "pip", "install", "--disable-pip-version-check", "-q", "-e", $McpDir))) {
            Fail "pip install non riuscito (con Python 3.14 prova un venv con py -3.13)"
        }
    }
    if (-not $DryRun) {
        if (Run-Native $VenvPy @("-c", "import mcp")) { Ok "SDK mcp importabile" }
        else { Fail "il pacchetto mcp non si importa nel venv" }
    }

    # -------------------------------------------------------------- 5. cartella di lavoro
    Step "5. Cartella di lavoro e regole"
    if (Test-Path $Workspace) { Ok "$Workspace presente" }
    else { Act "creo $Workspace" { New-Item -ItemType Directory -Force -Path $Workspace -ErrorAction Stop | Out-Null } }
    $tpl = Join-Path $Workspace "REGOLE_CLAUDECAD.md"
    Act "aggiorno $tpl (regole di riferimento)" { Copy-Item -Force $Rules $tpl }
    $cm = Join-Path $Workspace "CLAUDE.md"
    if (-not (Test-Path $cm)) { Act "creo $cm con le regole di lavoro" { Copy-Item $Rules $cm } }
    elseif ((Get-FileHash $cm).Hash -ne (Get-FileHash $Rules).Hash) {
        Warn "CLAUDE.md esistente non modificato: confrontalo con REGOLE_CLAUDECAD.md e aggiorna anche le istruzioni del Progetto nell'app"
    } else { Ok "CLAUDE.md aggiornato" }
}

# ------------------------------------------------------------------ 6. app Claude
if (-not $SkipDesktop) {
    Step "6. App Claude (claude_desktop_config.json)"
    # Posizioni note del file (l'app le ha cambiate tra una versione e l'altra):
    #   %LOCALAPPDATA%\Claude-Data\claude_<id>\                         (versioni recenti)
    #   %LOCALAPPDATA%\Packages\Claude_<id>\LocalCache\Roaming\Claude\  (pacchetto, versioni precedenti)
    #   %APPDATA%\Claude\                                                (installazione classica)
    # Si usa solo un file esistente, il piu' recente. L'installer non crea mai il file:
    # se lo creasse nella cartella sbagliata, l'app non lo leggerebbe.
    $cand = @()
    foreach ($d in @(Get-ChildItem -Path (Join-Path $env:LOCALAPPDATA "Claude-Data") -Directory -Filter "claude_*" -ErrorAction SilentlyContinue)) {
        $cand += Join-Path $d.FullName "claude_desktop_config.json"
    }
    foreach ($d in @(Get-ChildItem -Path (Join-Path $env:LOCALAPPDATA "Packages") -Directory -Filter "Claude_*" -ErrorAction SilentlyContinue)) {
        $cand += Join-Path $d.FullName "LocalCache\Roaming\Claude\claude_desktop_config.json"
    }
    $cand += Join-Path $env:APPDATA "Claude\claude_desktop_config.json"
    $found = @($cand | Where-Object { Test-Path $_ } | ForEach-Object { Get-Item $_ } | Sort-Object LastWriteTime -Descending)
    $targets = @()
    if ($found.Count -eq 0) {
        Warn "file di configurazione dell'app non trovato: apri l'app, Settings > Developer > Edit Config, e rilancia l'installer"
    } else {
        $targets = @($found[0].FullName)
        Info "file in uso (il piu' recente): $($found[0].FullName) ($($found[0].LastWriteTime))"
        foreach ($f in @($found | Select-Object -Skip 1)) {
            Warn "altro file di configurazione, non modificato (probabilmente vecchio): $($f.FullName) ($($f.LastWriteTime))"
        }
        if ($found[0].Length -lt 300) {
            Warn "il file in uso e' molto piccolo ($($found[0].Length) byte): verifica con Settings > Developer > Edit Config che sia quello dell'app"
        }
    }
    if ($targets.Count -gt 0 -and $desktopRunning -and -not $DryRun) {
        Warn "l'app Claude e' aperta: chiudila con Quit (icona nell'area di notifica) e rilancia l'installer. Configurazione non modificata"
        $targets = @()
    }
    # @( ... ) attorno all'if: un elenco di un solo elemento restituito da un if viene
    # "srotolato" in stringa, e $toolPy[0] diventerebbe il primo carattere del percorso
    $toolPy = @(if (Test-Path $VenvPy) { $VenvPy } else { $SysPy })
    if (-not $toolPy -and $targets.Count -gt 0) {
        Warn "nessun Python disponibile per modificare la configurazione dell'app: passo saltato"
        $targets = @()
    }
    foreach ($cfg in $targets) {
        $rest = @($toolPy | Select-Object -Skip 1)
        $cmdArgs = @(if ($Uninstall) { $ConfigTool, "remove", $cfg } else { $ConfigTool, "add", $cfg, $VenvPy, $Server })
        if ($DryRun) { $cmdArgs += "--dry-run" }
        if (Run-Native $toolPy[0] ($rest + $cmdArgs)) { Ok $cfg } else { Warn "modifica di $cfg non riuscita" }
    }
}

# ------------------------------------------------------------------ 7. Claude Code
if (-not $SkipClaudeCode) {
    Step "7. Claude Code"
    if (-not (Get-Command claude -ErrorAction SilentlyContinue)) { Warn "comando 'claude' non trovato: passo saltato" }
    else {
        Act "rimuovo l'eventuale registrazione precedente" {
            & claude mcp remove -s user claudecad 2>&1 | Out-Null
        }
        if (-not $Uninstall) {
            Act "registro claudecad (scope user)" {
                if (-not (Run-Native "claude" @("mcp", "add", "-s", "user", "claudecad", "--", $VenvPy, $Server))) {
                    Warn "claude mcp add non riuscito"
                }
            }
            if (-not $DryRun) {
                $list = & claude mcp list 2>&1 | Out-String
                if ($list -match "claudecad") { Ok "claudecad presente in 'claude mcp list'" }
                else { Warn "claudecad non compare in 'claude mcp list'" }
            }
        }
    }
}

# ------------------------------------------------------------------ 8. test
if (-not $Uninstall -and -not $SkipTests) {
    Step "8. Test automatici"
    if ($DryRun) { Info "[prova] eseguirei tests\run_tests.py con ogni FreeCADCmd" }
    else {
        foreach ($i in $Installs) {
            $global:LASTEXITCODE = 0
            $res = & $i.Cmd (Join-Path $Repo "tests\run_tests.py") 2>&1 | Out-String
            $fails = ($res -split "`n") | Where-Object { $_ -cmatch "^FAIL" }
            $summary = ([regex]::Match($res, "(\d+/\d+ test superati)")).Groups[1].Value
            if ($LASTEXITCODE -eq 0 -and $summary) { Ok "FreeCAD $($i.Ver), senza GUI: $summary" }
            else {
                $fails | ForEach-Object { Write-Host "   $_" -ForegroundColor Red }
                if (-not $summary) { $summary = "nessun riepilogo: i test si sono interrotti" }
                Warn "FreeCAD $($i.Ver), senza GUI: test non tutti superati ($summary): manda l'output di '$($i.Cmd)' tests\run_tests.py"
            }
        }
        if ($GuiTests) {
            if (Get-Process -Name FreeCAD -ErrorAction SilentlyContinue) {
                Warn "test GUI saltati: chiudi FreeCAD e rilancia con -GuiTests"
            } else {
                foreach ($i in $Installs) {
                    if (-not (Test-Path $i.Gui)) { Warn "freecad.exe non trovato accanto a $($i.Cmd): test GUI saltati"; continue }
                    $resFile = Join-Path $env:TEMP ("claudecad_gui_tests_" + $i.Ver + ".txt")
                    Remove-Item $resFile -ErrorAction SilentlyContinue
                    Info "FreeCAD $($i.Ver): test dentro la GUI (circa 10 minuti, FreeCAD si apre e si chiude da solo)"
                    $env:CLAUDECAD_GUI_RESULT = $resFile
                    $p = Start-Process -FilePath $i.Gui -ArgumentList ('"' + (Join-Path $Repo "tests\run_gui_tests.py") + '"') -PassThru
                    if (-not $p.WaitForExit(40 * 60 * 1000)) {
                        Stop-Process -Id $p.Id -Force -ErrorAction SilentlyContinue
                        Warn "FreeCAD $($i.Ver), GUI: oltre 40 minuti, interrotto"
                    }
                    Remove-Item Env:\CLAUDECAD_GUI_RESULT -ErrorAction SilentlyContinue
                    $txt = if (Test-Path $resFile) { Get-Content $resFile -Raw -Encoding UTF8 } else { "" }
                    $summary = ([regex]::Match($txt, "(\d+)/(\d+) test superati"))
                    $gfails = ($txt -split "`n") | Where-Object { $_ -cmatch "^FAIL" }
                    if ($summary.Success -and $summary.Groups[1].Value -eq $summary.Groups[2].Value) {
                        Ok "FreeCAD $($i.Ver), con GUI: $($summary.Value)"
                    } else {
                        $gfails | ForEach-Object { Write-Host "   $_" -ForegroundColor Red }
                        $s2 = if ($summary.Success) { $summary.Value } else { "nessun riepilogo" }
                        Warn "FreeCAD $($i.Ver), con GUI: $s2. Risultato completo: $resFile"
                    }
                }
            }
        }
        if (Test-Path $VenvPy) {
            $global:LASTEXITCODE = 0
            $res2 = & $VenvPy (Join-Path $Repo "tests\test_mcp_server.py") 2>&1 | Out-String
            $summary2 = ([regex]::Match($res2, "(\d+/\d+ test superati)")).Groups[1].Value
            if ($LASTEXITCODE -eq 0) { Ok "server MCP: $summary2" }
            else {
                ($res2 -split "`n") | Where-Object { $_ -match "^FAIL" } | ForEach-Object { Write-Host "   $_" -ForegroundColor Red }
                Warn "test del server MCP non superati ($summary2): manda l'output di tests\test_mcp_server.py"
            }
        }
    }
}

# ------------------------------------------------------------------ riepilogo
Step "Riepilogo"
if ($script:Warnings.Count -eq 0) { Ok "nessun avviso" }
else { $script:Warnings | ForEach-Object { Write-Host "   !!  $_" -ForegroundColor Yellow } }
if (-not $Uninstall -and -not $DryRun) {
    Write-Host ""
    Write-Host "Prossimi passi:"
    Write-Host "  1. apri FreeCAD: nella Report view 'ClaudeCAD: RPC avviato' e 'pannello ... disponibile'"
    Write-Host "  2. apri l'app Claude e una CHAT NUOVA nel Progetto FreeCAD"
    Write-Host "  3. chiedi: 'usa lo strumento version di claudecad' -> addon e server $verAddon"
}
