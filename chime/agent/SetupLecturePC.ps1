# ============================================================
#  講師PCのセットアップ（訓練の開始時・講師PCを交換したとき）
#  使い方：講師PCの一式（lecture_pc.zip）を展開し、SetupLecturePC.bat をダブルクリック（管理者として実行されます）
#  行うこと
#    1. 一式を C:\LecturePC にコピーする（前に入れてあれば上書きして新しい版にする）
#    2. 以前に手作業で入れた設定を片付ける
#       （タスク「StartHotspot」、スタートアップに置いたチャイムのショートカットなど）
#    3. Epson iProjection の自動起動を「講義のある日だけ」にする
#       （スタートアップのショートカットを C:\LecturePC へ移し、StartHotspot.ps1 から起動する）
#    4. モバイルホットスポットの省電力（つながる機器がないと自動でオフになる）を切る
#    5. ログイン時に動くタスクを、タスク スケジューラの \LecturePC\ に3つ登録する
#         StartHotspot … 講義のある日だけ、ホットスポットと iProjection を起動する（管理者の権限）
#         ChimeAgent   … チャイム音の常駐プログラム（同梱の Python で動かす）
#         ChimeScreen  … チャイムの画面（Edge のアプリモード。専用のプロファイルで、クリックしなくても音が出る）
#    6. デスクトップに「講義を止める（引き継ぎ用）」「講師PCの設定を消去」のショートカットを置く
#  元の状態（iProjection のショートカットの場所・Forwarding・省電力の値）は C:\LecturePC\setup_state.json に記録し、
#  （iProjection は、消去したあとは使わないため、消去のときにスタートアップへ戻さず削除する）
#  設定の消去（RemoveLecturePC.bat）でその状態に戻す。2回目以降のセットアップでは、最初に記録した元の状態を引き継ぐ。
#  ホットスポットのネットワーク名（SSID）とパスワードは変えない（Windows の設定で手作業で行う）
# ============================================================
$ErrorActionPreference = "Stop"
$Src       = $PSScriptRoot
$Install   = "C:\LecturePC"
$StateFile = Join-Path $Install "setup_state.json"
$LogFile   = Join-Path $Install "setup.log"
$TaskPath  = "\LecturePC\"
$ChimeUrl  = "https://telcation.f5.si/tools/chime/"
$AdminUrl  = "https://telcation.f5.si/tools/chime/admin"
$IcsKey    = "HKLM:\SYSTEM\CurrentControlSet\Services\icssvc\Settings"
$ProfileName = "LecturePC_ChimeScreen"   # チャイムの画面専用の Edge のプロファイル（ユーザーの LocalAppData の下）

$script:Logs = @()
$script:Done = $false
function Say([string]$Message) {
    Write-Host $Message
    $script:Logs += "$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') $Message"
}
function Pause-Close {
    Read-Host "Enter キーで閉じます" | Out-Null
}

# ---------- このPCにログインしているアカウント（管理者として動いているアカウントとは別のことがある） ----------
function Get-SessionUser {
    $u = (Get-CimInstance Win32_ComputerSystem).UserName
    if (-not $u) {
        $ex = Get-CimInstance Win32_Process -Filter "Name='explorer.exe'" | Select-Object -First 1
        if ($ex) {
            $o = Invoke-CimMethod -InputObject $ex -MethodName GetOwner
            if ($o.User) { $u = "$($o.Domain)\$($o.User)" }
        }
    }
    return $u
}

# そのアカウントのフォルダ（デスクトップ・スタートアップなど。OneDrive に移したデスクトップにも対応）
function Get-UserFolder([string]$Sid, [string]$Name) {
    $key = "Registry::HKEY_USERS\$Sid\Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders"
    $raw = (Get-Item -LiteralPath $key).GetValue($Name, $null, 'DoNotExpandEnvironmentNames')
    if (-not $raw) { throw "アカウントのフォルダ（$Name）が見つかりません" }
    $prof = (Get-CimInstance Win32_UserProfile -Filter "SID='$Sid'").LocalPath
    $raw = [regex]::Replace($raw, '%USERPROFILE%', $prof.Replace('$', '$$'), 'IgnoreCase')
    return [Environment]::ExpandEnvironmentVariables($raw)
}

function Read-Shortcut([string]$Path) {
    $sc = (New-Object -ComObject WScript.Shell).CreateShortcut($Path)
    return "$($sc.TargetPath) $($sc.Arguments)"
}

function New-Shortcut([string]$Path, [string]$Target, [string]$Description) {
    $sc = (New-Object -ComObject WScript.Shell).CreateShortcut($Path)
    $sc.TargetPath = $Target
    $sc.WorkingDirectory = Split-Path $Target
    $sc.Description = $Description
    $sc.Save()
}

# 移動先に同じ名前があれば上書きせず、名前に番号を付ける
function Move-Unique([string]$Path, [string]$DestDir) {
    New-Item -ItemType Directory -Force -Path $DestDir | Out-Null
    $name = Split-Path $Path -Leaf
    $dest = Join-Path $DestDir $name
    $n = 1
    while (Test-Path -LiteralPath $dest) {
        $dest = Join-Path $DestDir ("{0}_{1}{2}" -f [IO.Path]::GetFileNameWithoutExtension($name), $n, [IO.Path]::GetExtension($name))
        $n++
    }
    Move-Item -LiteralPath $Path -Destination $dest
    return $dest
}

try {
    # ---------- 0. 確かめる ----------
    if ([IO.Path]::GetFullPath($Src).TrimEnd('\') -ieq $Install) {
        throw "C:\LecturePC の中からは実行できません。新しい lecture_pc.zip を展開したフォルダの SetupLecturePC.bat を実行してください"
    }
    foreach ($f in @("StartHotspot.ps1", "StopLecture.ps1", "StopLecture.bat", "RemoveLecturePC.ps1", "RemoveLecturePC.bat",
                     "chime_agent\chime_agent.py", "chime_agent\python\pythonw.exe")) {
        if (-not (Test-Path -LiteralPath (Join-Path $Src $f))) {
            throw "一式のファイルが足りません（$f）。lecture_pc.zip を「すべて展開」したフォルダから実行してください"
        }
    }
    $user = Get-SessionUser
    if (-not $user) { throw "このPCにログインしているアカウントがわかりません" }
    $sid = ([Security.Principal.NTAccount]$user).Translate([Security.Principal.SecurityIdentifier]).Value
    $desktop  = Get-UserFolder $sid "Desktop"
    $startup  = Get-UserFolder $sid "Startup"
    $localApp = Get-UserFolder $sid "Local AppData"
    $commonStartup = [Environment]::GetFolderPath("CommonStartup")
    $edge = (Get-ItemProperty -LiteralPath "HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\msedge.exe" -ErrorAction SilentlyContinue).'(default)'
    if (-not $edge -or -not (Test-Path -LiteralPath $edge)) {
        $edge = @("${env:ProgramFiles(x86)}\Microsoft\Edge\Application\msedge.exe", "$env:ProgramFiles\Microsoft\Edge\Application\msedge.exe") |
                Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1
    }
    if (-not $edge) { throw "Microsoft Edge（msedge.exe）が見つかりません" }

    $state = $null
    if (Test-Path -LiteralPath $StateFile) {
        $state = Get-Content -LiteralPath $StateFile -Raw -Encoding UTF8 | ConvertFrom-Json
    }

    Write-Host ""
    Write-Host "講師PCのセットアップをします。"
    Write-Host "  設定するアカウント：$user"
    Write-Host "  入れる場所　　　　：$Install"
    if ($state) {
        Write-Host "  前に $($state.installed) にセットアップしてあります。新しい版に入れ替えます（記録した元の状態は引き継ぎます）"
    }
    Write-Host "  チャイムの画面・チャイム音の常駐プログラム・講義のある日だけのホットスポットと iProjection を、"
    Write-Host "  ログイン時に自動で起動するようにします。今動いているチャイムは、いったん止めてから起動し直します。"
    Write-Host ""
    $answer = Read-Host "セットアップしてよろしいですか？ Y を入力して Enter（ほかのキーで中止）"
    if ($answer -notmatch '^[YyＹｙ]') {
        Write-Host "中止しました。何も変えていません。"
        Pause-Close
        exit 0
    }
    Say "---- 講師PCのセットアップ（$user）----"

    # ---------- 1. 今動いているチャイムを止め、一式をコピーする ----------
    foreach ($t in @(Get-ScheduledTask -TaskPath $TaskPath -ErrorAction SilentlyContinue)) {
        Stop-ScheduledTask -TaskPath $TaskPath -TaskName $t.TaskName -ErrorAction SilentlyContinue
    }
    & (Join-Path $Src "StopLecture.ps1") -NoPrompt -ChimeOnly
    Start-Sleep -Seconds 1

    New-Item -ItemType Directory -Force -Path $Install | Out-Null
    # 管理者の権限で動く StartHotspot.ps1 をほかの人が書き換えられないよう、書き込みは管理者だけにする
    # （チャイムの常駐プログラムのフォルダだけは、記録と控えを書くため、ログインするアカウントにも書き込みを許す）
    & icacls $Install /inheritance:r /grant:r "*S-1-5-18:(OI)(CI)F" "*S-1-5-32-544:(OI)(CI)F" "*S-1-5-32-545:(OI)(CI)RX" /C /Q | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "C:\LecturePC のアクセス権を設定できませんでした（icacls $LASTEXITCODE）" }

    $agentDir = Join-Path $Install "chime_agent"
    if (Test-Path -LiteralPath (Join-Path $agentDir "python")) {
        Remove-Item -LiteralPath (Join-Path $agentDir "python") -Recurse -Force   # 古い版の Python を残さない（記録と控えは残す）
    }
    foreach ($f in @("StartHotspot.ps1", "StopLecture.ps1", "StopLecture.bat", "RemoveLecturePC.ps1", "RemoveLecturePC.bat", "使い方.txt")) {
        $p = Join-Path $Src $f
        if (Test-Path -LiteralPath $p) { Copy-Item -LiteralPath $p -Destination $Install -Force }
    }
    Copy-Item -LiteralPath (Join-Path $Src "chime_agent") -Destination $Install -Recurse -Force
    Get-ChildItem -LiteralPath $Install -Recurse -File | Unblock-File
    & icacls $agentDir /grant "*${sid}:(OI)(CI)M" /C /Q | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "chime_agent フォルダのアクセス権を設定できませんでした（icacls $LASTEXITCODE）" }
    Say "1. 一式を $Install にコピーしました"

    # ---------- 元の状態の記録（初めてのときだけ。2回目以降は最初の記録を引き継ぐ） ----------
    if (-not $state) {
        $ics = Get-ItemProperty -LiteralPath $IcsKey -Name "PeerlessTimeoutEnabled" -ErrorAction SilentlyContinue
        $state = [pscustomobject]@{
            installed  = (Get-Date -Format "yyyy-MM-dd HH:mm")
            user       = $user
            sid        = $sid
            iprojection = @()     # {name, from, copied}
            peerless   = [pscustomobject]@{ exists = [bool]$ics; value = $(if ($ics) { [int]$ics.PeerlessTimeoutEnabled } else { $null }) }
            forwarding = @(Get-NetIPInterface -ErrorAction SilentlyContinue |
                           ForEach-Object { [pscustomobject]@{ alias = $_.InterfaceAlias; family = "$($_.AddressFamily)"; forwarding = "$($_.Forwarding)" } })
            shortcuts  = @()
            profile    = ""
            migrated   = @()
        }
    }
    $state.installed = (Get-Date -Format "yyyy-MM-dd HH:mm")
    if ($state.user -ne $user) {
        Say "   （前のセットアップは $($state.user) でした。今回は $user に設定します）"
        $state.user = $user
        $state.sid = $sid
    }
    $ipro = @($state.iprojection | Where-Object { $_ })       # JSON の空の配列が $null 1つにならないように
    $migrated = @($state.migrated | Where-Object { $_ })

    # ---------- 2. 以前に手作業で入れた設定を片付ける ----------
    $oldDirs = @()
    foreach ($name in @("StartHotspot", "モバイルホットスポット自動起動")) {
        $t = Get-ScheduledTask -TaskPath "\" -TaskName $name -ErrorAction SilentlyContinue
        if ($t) {
            $a = ($t.Actions | Select-Object -First 1)
            $line = "$($a.Execute) $($a.Arguments)"
            if ($a.Arguments -match '-File\s+"?([^"]+?\.ps1)') { $oldDirs += (Split-Path $Matches[1]) }
            Unregister-ScheduledTask -TaskPath "\" -TaskName $name -Confirm:$false
            $migrated += "タスク「$name」を削除しました（$line）"
            Say "2. 以前のタスク「$name」を削除しました"
        }
    }
    # 以前の StartHotspot のフォルダに移してあった iProjection のショートカット（もとはスタートアップにあった）
    foreach ($d in $oldDirs) {
        foreach ($lnk in @(Get-ChildItem -LiteralPath $d -Filter "*iProjection*.lnk" -File -ErrorAction SilentlyContinue)) {
            if ($ipro | Where-Object { $_.name -eq $lnk.Name }) { continue }
            Move-Item -LiteralPath $lnk.FullName -Destination (Join-Path $Install $lnk.Name) -Force
            $ipro += [pscustomobject]@{ name = $lnk.Name; from = (Join-Path $startup $lnk.Name); copied = $false }
            Say "2. 以前のフォルダ（$d）の $($lnk.Name) を引き継ぎました（消去のときは削除します）"
        }
    }
    # スタートアップに置いたチャイムのショートカット（常駐プログラム・start_chime.bat・Edge のアプリ）
    $oldStartup = Join-Path $Install "old_startup"
    foreach ($dir in @($startup, $commonStartup)) {
        foreach ($f in @(Get-ChildItem -LiteralPath $dir -File -ErrorAction SilentlyContinue)) {
            $what = $f.Name
            if ($f.Extension -ieq ".lnk") { $what = "$($f.Name) $(Read-Shortcut $f.FullName)" }
            $isChime = $what -match 'start_chime_agent|chime_agent\.py|start_chime\.bat|telcation\.f5\.si/tools/chime' -or
                       ($f.BaseName -eq "チャイム" -and $what -match '--app-id')
            if ($isChime) {
                $to = Move-Unique $f.FullName $oldStartup
                $migrated += "スタートアップの $($f.Name) を $to に移しました"
                Say "2. スタートアップの $($f.Name) を片付けました（$to に移動）"
            }
        }
    }

    # ---------- 3. iProjection の自動起動を「講義のある日だけ」にする ----------
    foreach ($dir in @($startup, $commonStartup)) {
        foreach ($lnk in @(Get-ChildItem -LiteralPath $dir -Filter "*iProjection*.lnk" -File -ErrorAction SilentlyContinue)) {
            Move-Item -LiteralPath $lnk.FullName -Destination (Join-Path $Install $lnk.Name) -Force
            $ipro = @($ipro | Where-Object { $_.name -ne $lnk.Name })
            $ipro += [pscustomobject]@{ name = $lnk.Name; from = $lnk.FullName; copied = $false }
            Say "3. スタートアップの $($lnk.Name) を $Install に移しました（講義のある日だけ起動。消去のときは削除します）"
        }
    }
    if (-not (Get-ChildItem -LiteralPath $Install -Filter "*iProjection*.lnk" -File -ErrorAction SilentlyContinue)) {
        # スタートアップになかったとき：スタートメニューのショートカットを写して使う（消去のときは消すだけ）
        $menu = @([Environment]::GetFolderPath("CommonPrograms"), (Split-Path $startup)) |
                ForEach-Object { Get-ChildItem -LiteralPath $_ -Recurse -Filter "*iProjection*.lnk" -File -ErrorAction SilentlyContinue } |
                Select-Object -First 1
        if ($menu) {
            Copy-Item -LiteralPath $menu.FullName -Destination (Join-Path $Install $menu.Name)
            $ipro += [pscustomobject]@{ name = $menu.Name; from = $menu.FullName; copied = $true }
            Say "3. スタートアップに iProjection がなかったため、スタートメニューの $($menu.Name) を写して使います"
        } else {
            Say "3. 【注意】iProjection のショートカットが見つかりません。講義のある日も iProjection は自動で起動しません"
        }
    }
    $state.iprojection = @($ipro)
    $state.migrated = @($migrated)

    # ---------- 4. ホットスポットの省電力を切る ----------
    if (-not (Test-Path -LiteralPath $IcsKey)) { New-Item -Path $IcsKey -Force | Out-Null }
    New-ItemProperty -LiteralPath $IcsKey -Name "PeerlessTimeoutEnabled" -PropertyType DWord -Value 0 -Force | Out-Null
    Say "4. ホットスポットの省電力（つながる機器がないと自動でオフ）を切りました"

    # ---------- 5. ログイン時のタスク ----------
    $ps = Join-Path $env:SystemRoot "System32\WindowsPowerShell\v1.0\powershell.exe"
    $settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
                -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew -Priority 4
    function New-LogonTrigger([string]$Delay) {
        $t = New-ScheduledTaskTrigger -AtLogOn -User $user
        if ($Delay) { $t.Delay = $Delay }
        return $t
    }
    $state.profile = Join-Path $localApp $ProfileName
    $tasks = @(
        @{ Name = "StartHotspot"; RunLevel = "Highest"; Delay = "";
           Action = New-ScheduledTaskAction -Execute $ps -Argument "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$Install\StartHotspot.ps1`"";
           Desc = "講義のある日だけ、モバイルホットスポットと Epson iProjection を起動する（講師PCの一式）" },
        @{ Name = "ChimeAgent"; RunLevel = "Limited"; Delay = "";
           Action = New-ScheduledTaskAction -Execute "$agentDir\python\pythonw.exe" -Argument "`"$agentDir\chime_agent.py`"" -WorkingDirectory $agentDir;
           Desc = "チャイム音の常駐プログラム（講師PCの一式）" },
        @{ Name = "ChimeScreen"; RunLevel = "Limited"; Delay = "PT20S";   # ネットワークがつながるのを少し待つ
           Action = New-ScheduledTaskAction -Execute $edge -Argument ("--app=$ChimeUrl --start-maximized --user-data-dir=`"$($state.profile)`" " +
                    "--autoplay-policy=no-user-gesture-required --no-first-run --no-default-browser-check");
           Desc = "チャイムの画面（Edge のアプリモード。講義のない日は画面がすぐ閉じる。講師PCの一式）" }
    )
    foreach ($t in $tasks) {
        $principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel $t.RunLevel
        Register-ScheduledTask -TaskPath $TaskPath -TaskName $t.Name -Action $t.Action -Trigger (New-LogonTrigger $t.Delay) `
            -Principal $principal -Settings $settings -Description $t.Desc -Force | Out-Null
    }
    Say "5. タスク スケジューラの \LecturePC\ に StartHotspot・ChimeAgent・ChimeScreen を登録しました"

    # ---------- 6. デスクトップのショートカット ----------
    $links = @(
        @{ File = "講義を止める（引き継ぎ用）.lnk"; Target = "$Install\StopLecture.bat";
           Desc = "授業の途中でほかの講師に渡すとき、今日だけチャイム・ホットスポット・iProjection を止める" },
        @{ File = "講師PCの設定を消去.lnk"; Target = "$Install\RemoveLecturePC.bat";
           Desc = "訓練の終了時・PCの交換時に、講師PCの設定を消してセットアップ前の状態に戻す" }
    )
    $state.shortcuts = @()
    foreach ($l in $links) {
        $p = Join-Path $desktop $l.File
        New-Shortcut $p $l.Target $l.Desc
        $state.shortcuts += $p
    }
    Say "6. デスクトップに「講義を止める（引き継ぎ用）」「講師PCの設定を消去」を置きました"

    $state | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath $StateFile -Encoding UTF8

    # ---------- 今すぐ起動する ----------
    foreach ($name in @("StartHotspot", "ChimeAgent", "ChimeScreen")) {
        Start-ScheduledTask -TaskPath $TaskPath -TaskName $name
    }
    Say "セットアップが終わりました。チャイムなどを起動しました（講義のない日は、ホットスポット・iProjection は起動せず、チャイムの画面はすぐ閉じます）"
    $script:Done = $true
} catch {
    Say "【エラー】セットアップを最後まで行えませんでした：$($_.Exception.Message)"
    Say "   途中まで変わっている場合は、原因を直してから、もう一度 SetupLecturePC.bat を実行してください"
} finally {
    if ($script:Logs.Count -gt 0 -and (Test-Path -LiteralPath $Install)) {
        try { $script:Logs | Out-File -FilePath $LogFile -Append -Encoding utf8 } catch { }
    }
}

if (-not $script:Done) { Pause-Close; exit 1 }
Write-Host ""
Write-Host "確かめること："
Write-Host "  ・チャイムの設定（$AdminUrl）の「教室のPCにインストール」の表に、このPC（$env:COMPUTERNAME）が「動いています」と出る"
Write-Host "  ・Windows の設定 →「ネットワークとインターネット」→「モバイル ホットスポット」の「省電力」がオフ"
Write-Host "  ・Edge のアプリ（PWA）としてチャイムを入れてあれば、edge://apps でアンインストールする（画面が2つ開かないように）"
Write-Host "  ・記録：$LogFile"
Pause-Close
