# ============================================================
#  講師PCの設定の消去（訓練の終了時・講師PCを交換して手放すとき）
#  使い方：デスクトップの「講師PCの設定を消去」、または C:\LecturePC\RemoveLecturePC.bat をダブルクリック
#          （管理者として実行されます）
#  SetupLecturePC.ps1 が記録した元の状態（C:\LecturePC\setup_state.json）に戻す（iProjection の自動起動だけは戻さず、なくす）
#    1. チャイム・ホットスポット・iProjection を止める（StopLecture.ps1 と同じ）
#    2. タスク スケジューラの \LecturePC\ のタスク（StartHotspot・ChimeAgent・ChimeScreen）を削除する
#    3. iProjection の自動起動をなくす（C:\LecturePC に移したショートカットは戻さず、スタートアップに残っているものも削除する。
#       消去したあとは iProjection を使わないため）
#    4. ホットスポットの省電力・Forwarding を元の値に戻す
#    5. デスクトップのショートカットと、チャイムの画面専用の Edge のプロファイルを削除する
#    6. C:\LecturePC を削除する
#  以前に手作業で入れていた設定（タスク「StartHotspot」など。セットアップで片付けたもの）は戻さない
#  ホットスポットのネットワーク名（SSID）とパスワードは変えない
# ============================================================
$ErrorActionPreference = "Continue"
$Install   = "C:\LecturePC"
$StateFile = Join-Path $Install "setup_state.json"
$TaskPath  = "\LecturePC\"
$IcsKey    = "HKLM:\SYSTEM\CurrentControlSet\Services\icssvc\Settings"
# C:\LecturePC を削除できるよう、その中にいないようにする
# （Set-Location は PowerShell の中の場所だけを変える。Windows から見た「今いるフォルダ」も移さないと、フォルダが使用中のまま残る）
Set-Location -LiteralPath $env:SystemRoot
[Environment]::CurrentDirectory = $env:SystemRoot
$script:Problems = 0
function Say([string]$Message) { Write-Host $Message }
function Warn([string]$Message) { Write-Host $Message -ForegroundColor Yellow; $script:Problems++ }

if (-not (Test-Path -LiteralPath $StateFile)) {
    Write-Host "セットアップの記録（$StateFile）がありません。"
    Write-Host "このPCは SetupLecturePC.bat でセットアップしていないか、すでに消去してあります。何も変えていません。"
    Read-Host "Enter キーで閉じます" | Out-Null
    exit 0
}
$state = Get-Content -LiteralPath $StateFile -Raw -Encoding UTF8 | ConvertFrom-Json

Write-Host ""
Write-Host "講師PCの設定を消去し、セットアップ前の状態に戻します。"
Write-Host "  セットアップ：$($state.installed)（$($state.user)）"
Write-Host "  チャイム・ホットスポット・iProjection を止め、ログイン時の自動起動をやめて、$Install を削除します。"
Write-Host "  iProjection の自動起動もなくします（スタートアップには戻さず、スタートアップに残っているものも削除します）"
Write-Host ""
$answer = Read-Host "消去してよろしいですか？ Y を入力して Enter（ほかのキーで中止）"
if ($answer -notmatch '^[YyＹｙ]') {
    Write-Host "中止しました。何も変えていません。"
    Read-Host "Enter キーで閉じます" | Out-Null
    exit 0
}

# ---------- 1. 止める ----------
foreach ($t in @(Get-ScheduledTask -TaskPath $TaskPath -ErrorAction SilentlyContinue)) {
    Stop-ScheduledTask -TaskPath $TaskPath -TaskName $t.TaskName -ErrorAction SilentlyContinue
}
$stop = Join-Path $Install "StopLecture.ps1"
if (Test-Path -LiteralPath $stop) { & $stop -NoPrompt } else { Warn "1. StopLecture.ps1 がないため、止める処理を飛ばしました" }

# ---------- 2. タスク ----------
$tasks = @(Get-ScheduledTask -TaskPath $TaskPath -ErrorAction SilentlyContinue)
foreach ($t in $tasks) { Unregister-ScheduledTask -TaskPath $TaskPath -TaskName $t.TaskName -Confirm:$false }
try {
    $svc = New-Object -ComObject Schedule.Service
    $svc.Connect()
    $svc.GetFolder("\").DeleteFolder("LecturePC", 0)
} catch { }
Say "2. ログイン時のタスクを削除しました（$($tasks.Count)件）"

# ---------- 3. iProjection の自動起動をなくす ----------
# C:\LecturePC に移したショートカットは、6. で C:\LecturePC と一緒に消える（スタートアップには戻さない）。
# スタートアップに残っているもの（あとから入れ直されたものなど）も削除する
$startups = @([Environment]::GetFolderPath("CommonStartup"))
$startups += @($state.iprojection | Where-Object { $_ -and -not $_.copied } | ForEach-Object { Split-Path $_.from })
try {
    $key = "Registry::HKEY_USERS\$($state.sid)\Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders"
    $raw = (Get-Item -LiteralPath $key -ErrorAction Stop).GetValue("Startup", $null, 'DoNotExpandEnvironmentNames')
    $prof = (Get-CimInstance Win32_UserProfile -Filter "SID='$($state.sid)'").LocalPath
    if ($raw -and $prof) {
        $startups += [Environment]::ExpandEnvironmentVariables([regex]::Replace($raw, '%USERPROFILE%', $prof.Replace('$', '$$'), 'IgnoreCase'))
    }
} catch { }   # アカウントがログインしていないなど：記録した場所と全員のスタートアップだけを見る
$removed = 0
foreach ($dir in ($startups | Where-Object { $_ } | Select-Object -Unique)) {
    foreach ($lnk in @(Get-ChildItem -LiteralPath $dir -Filter "*iProjection*.lnk" -File -ErrorAction SilentlyContinue)) {
        Remove-Item -LiteralPath $lnk.FullName -Force -ErrorAction SilentlyContinue
        if (Test-Path -LiteralPath $lnk.FullName) { Warn "3. $($lnk.FullName) を削除できませんでした" } else { $removed++ }
    }
}
Say "3. iProjection の自動起動をなくしました（スタートアップから削除：$removed 件）"

# ---------- 4. ホットスポットの省電力・Forwarding ----------
try {
    if ($state.peerless.exists) {
        New-ItemProperty -LiteralPath $IcsKey -Name "PeerlessTimeoutEnabled" -PropertyType DWord -Value ([int]$state.peerless.value) -Force | Out-Null
    } else {
        Remove-ItemProperty -LiteralPath $IcsKey -Name "PeerlessTimeoutEnabled" -ErrorAction SilentlyContinue
    }
    Say "4. ホットスポットの省電力の設定を元に戻しました"
} catch {
    Warn "4. ホットスポットの省電力の設定を戻せませんでした（$($_.Exception.Message)）"
}
$fw = 0
foreach ($f in @($state.forwarding | Where-Object { $_ -and $_.forwarding -eq "Disabled" })) {
    $now = Get-NetIPInterface -InterfaceAlias $f.alias -AddressFamily $f.family -ErrorAction SilentlyContinue
    if ($now -and "$($now.Forwarding)" -ne "Disabled") {
        Set-NetIPInterface -InterfaceAlias $f.alias -AddressFamily $f.family -Forwarding Disabled -ErrorAction SilentlyContinue
        $fw++
    }
}
Say "4. Forwarding を元に戻しました（$fw 件）"

# ---------- 5. デスクトップのショートカット・Edge のプロファイル ----------
foreach ($p in @($state.shortcuts | Where-Object { $_ })) {
    Remove-Item -LiteralPath $p -Force -ErrorAction SilentlyContinue
}
Say "5. デスクトップのショートカットを削除しました"
if ($state.profile -and (Test-Path -LiteralPath $state.profile)) {
    $gone = $false
    for ($i = 0; $i -lt 10 -and -not $gone; $i++) {   # チャイムの画面（Edge）が閉じ終わるのを待つ
        Remove-Item -LiteralPath $state.profile -Recurse -Force -ErrorAction SilentlyContinue
        $gone = -not (Test-Path -LiteralPath $state.profile)
        if (-not $gone) { Start-Sleep -Seconds 1 }
    }
    if ($gone) { Say "5. チャイムの画面専用の Edge のプロファイルを削除しました" }
    else { Warn "5. Edge のプロファイル（$($state.profile)）を削除できませんでした。PCを再起動したあとに、手で削除してください" }
}

# ---------- 6. C:\LecturePC ----------
Remove-Item -LiteralPath $Install -Recurse -Force -ErrorAction SilentlyContinue
if (Test-Path -LiteralPath $Install) {
    # 使用中で消せないとき：この画面（PowerShell）を閉じたあとに、もう一度消す
    $again = "Wait-Process -Id $PID -ErrorAction SilentlyContinue; Start-Sleep -Seconds 2; Remove-Item -LiteralPath '$Install' -Recurse -Force"
    Start-Process -FilePath (Join-Path $PSHOME "powershell.exe") -ArgumentList "-NoProfile -WindowStyle Hidden -Command `"$again`"" `
        -WorkingDirectory $env:SystemRoot -WindowStyle Hidden
    Say "6. $Install は使用中のため、この画面を閉じたあとに削除します（残っていたら、PCを再起動してから手で削除してください）"
} else {
    Say "6. $Install を削除しました"
}

Write-Host ""
if ($script:Problems -eq 0) {
    Write-Host "消去が終わりました。次にログインしたときから、チャイム・ホットスポット・iProjection は講師PCの一式では起動しません。"
} else {
    Write-Host "消去は終わりましたが、黄色の項目（$($script:Problems)件）は手で確かめてください。" -ForegroundColor Yellow
}
if (@($state.migrated | Where-Object { $_ }).Count -gt 0) {
    Write-Host "（セットアップのときに片付けた、以前の手作業の設定は戻していません）"
}
Write-Host "チャイムの設定画面の「教室のPCにインストール」の表には、このPCの名前がしばらく残ります（15分ほどで「取りに来ていません」になります）。"
Read-Host "Enter キーで閉じます" | Out-Null
