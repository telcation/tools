# ============================================================
#  講師用PCのログイン時に実行（タスク スケジューラの「StartHotspot」）
#  ・講義のある日だけ、モバイルホットスポットと Epson iProjection を起動する
#  ・講義のない日（チャイムの設定の「チャイムなし（講義なし）」の日、訓練日でない日）は何も起動しない
#  ・判定はサーバー（チャイムと同じ設定）に問い合わせる。サーバーに届かないときは、いつもどおり起動する
#  ・記録は同じフォルダの StartHotspot.log
#  ・iProjection は、このファイルと同じフォルダにある「*iProjection*.lnk」（スタートアップから移したショートカット）で起動する
#  配布元：https://telcation.f5.si/tools/chime/agent/lecture_pc.zip（講師PCの一式。SetupLecturePC.bat で C:\LecturePC に入れる）
#          telcation/tools の chime/agent
# ============================================================
$CheckUrl    = "https://telcation.f5.si/tools/chime/active.json"
# スタートアップから移したショートカット（名前に版が入るので、版が変わっても見つかるように探す）
$IProjection = Get-ChildItem -LiteralPath $PSScriptRoot -Filter "*iProjection*.lnk" -File -ErrorAction SilentlyContinue | Select-Object -First 1
$LogFile     = Join-Path $PSScriptRoot "StartHotspot.log"
$CheckLimit  = 15   # 問い合わせを続ける最大の秒数（ログイン直後でネットワークがまだつながっていないとき）

function Write-Log([string]$Message) {
    try {
        if ((Test-Path $LogFile) -and (Get-Item $LogFile).Length -gt 100KB) {
            Move-Item $LogFile "$LogFile.old" -Force
        }
        "$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') $Message" | Out-File -FilePath $LogFile -Append -Encoding utf8
    } catch { }
}

# ---------- 1. 今日は講義のある日か（サーバーに問い合わせる） ----------
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
$active = $true
$reason = "サーバーに届かなかったため、講義のある日として起動します"
$timer = [Diagnostics.Stopwatch]::StartNew()
while ($timer.Elapsed.TotalSeconds -lt $CheckLimit) {
    try {
        $r = Invoke-RestMethod -Uri $CheckUrl -TimeoutSec 5 -UseBasicParsing
        $active = [bool]$r.active
        $reason = "サーバーの判定：$($r.date) $($r.content) → " + $(if ($active) { "講義あり" } else { "講義なし" })
        break
    } catch {
        Start-Sleep -Milliseconds 500
    }
}
Write-Log "$reason（$([int]$timer.Elapsed.TotalSeconds)秒）"
if (-not $active) {
    Write-Log "ホットスポットと iProjection は起動しません"
    exit 0
}

# ---------- 2. モバイルホットスポットを起動する ----------
try {
    $connectionProfile = [Windows.Networking.Connectivity.NetworkInformation,Windows.Networking.Connectivity,ContentType=WindowsRuntime]::GetInternetConnectionProfile()
    if ($null -eq $connectionProfile) {
        $connectionProfile = [Windows.Networking.Connectivity.NetworkInformation,Windows.Networking.Connectivity,ContentType=WindowsRuntime]::GetConnectionProfiles() | Where-Object { $_.GetNetworkConnectivityLevel() -ne "None" } | Select-Object -First 1
    }
    if ($null -ne $connectionProfile) {
        $tetheringManager = [Windows.Networking.NetworkOperators.NetworkOperatorTetheringManager,Windows.Networking.NetworkOperators,ContentType=WindowsRuntime]::CreateFromConnectionProfile($connectionProfile)
        if ($tetheringManager.TetheringOperationalState -ne "On") {
            $op = $tetheringManager.StartTetheringAsync()
            # 起動の完了を確かめる（オンになった時点で次へ進む。最大5秒）
            for ($i = 0; $i -lt 25; $i++) {
                if ($tetheringManager.TetheringOperationalState -eq "On") { break }
                Start-Sleep -Milliseconds 200
            }
        }
        Write-Log "ホットスポット：$($tetheringManager.TetheringOperationalState)"
    } else {
        Write-Log "ホットスポット：ネットワークの接続が見つからないため起動できませんでした"
    }
} catch {
    Write-Log "ホットスポット：起動に失敗しました（$($_.Exception.Message)）"
}
# ホットスポットにつながった機器（プロジェクターなど）の通信を受け渡すために必要（無効にするとホットスポットにつながらなくなる）
Set-NetIPInterface -Forwarding Enabled -ErrorAction SilentlyContinue

# ---------- 3. Epson iProjection を起動する ----------
if ($null -ne $IProjection) {
    Start-Process -FilePath $IProjection.FullName
    Write-Log "iProjection を起動しました（$($IProjection.Name)）"
} else {
    Write-Log "iProjection：ショートカット（*iProjection*.lnk）が $PSScriptRoot に見つかりません"
}
