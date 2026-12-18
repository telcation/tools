# ============================================================
#  講師用PCを、授業の途中でほかの講師に引き継ぐときに実行する
#  このPCを、今だけ「講義のない日」と同じ状態にします。
#    1. チャイム音の常駐プログラム（chime_agent）を止める
#    2. チャイムの画面を閉じる
#    3. モバイルホットスポットを止める
#    4. Epson iProjection を終了する
#  このPCの設定やサーバーの設定は変えません。次にログインしたとき（翌日など）は、いつもどおり起動します。
#  使い方：StopLecture.bat をダブルクリック（管理者として実行されます）
#  ほかのスクリプトからも使う：
#    -NoPrompt   確認と「Enter キーで閉じます」を出さない（RemoveLecturePC.ps1・SetupLecturePC.ps1 から）
#    -ChimeOnly  1・2（チャイム）だけ止め、ホットスポットと iProjection はそのまま（セットアップで更新するとき）
# ============================================================
param([switch]$NoPrompt, [switch]$ChimeOnly)
$ErrorActionPreference = "Continue"
$LogFile = Join-Path $PSScriptRoot "StopLecture.log"
function Say([string]$Message) {
    Write-Host $Message
    try { "$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') $Message" | Out-File -FilePath $LogFile -Append -Encoding utf8 } catch { }
}

if (-not $NoPrompt) {
    Write-Host ""
    Write-Host "このPCを「講義のない日」と同じ状態にします。"
    Write-Host "  チャイム音の常駐プログラム・チャイムの画面・モバイルホットスポット・Epson iProjection を止めます。"
    Write-Host "  （ホットスポットを止めると、プロジェクターへの投影も切れます）"
    Write-Host ""
    $answer = Read-Host "止めてよろしいですか？ Y を入力して Enter（ほかのキーで中止）"
    if ($answer -notmatch '^[YyＹｙ]') {
        Write-Host "中止しました。何も変えていません。"
        Read-Host "Enter キーで閉じます" | Out-Null
        exit 0
    }
    Say "---- 引き継ぎのため、講義のない状態にします ----"
} elseif ($ChimeOnly) {
    Say "---- 講師PCのセットアップのため、チャイムを止めます ----"
} else {
    Say "---- 講師PCの設定の消去のため、講義のない状態にします ----"
}

# ---------- 1. チャイム音の常駐プログラム ----------
$agents = @(Get-CimInstance Win32_Process -Filter "Name LIKE 'python%'" | Where-Object { $_.CommandLine -like "*chime_agent.py*" })
if ($agents.Count -eq 0) {
    Say "1. チャイム音の常駐プログラム：動いていません"
} else {
    foreach ($a in $agents) { Stop-Process -Id $a.ProcessId -Force -ErrorAction SilentlyContinue }
    Say "1. チャイム音の常駐プログラム：止めました（$($agents.Count)件）"
}

# ---------- 2. チャイムの画面（タイトルがちょうど「チャイム」のウィンドウ） ----------
# Edge のアプリとして開いた画面は、ほかの Edge のウィンドウと同じプロセスで動くことがあるため、
# ウィンドウを1つずつ調べて、タイトルが「チャイム」のものにだけ「閉じる」を送る（× を押したのと同じ）
if (-not ("ChimeWindows" -as [type])) {  # 同じ PowerShell の中で2回目に呼ばれたときは、作ってあるものを使う
Add-Type -TypeDefinition @"
using System;
using System.Collections.Generic;
using System.Runtime.InteropServices;
using System.Text;
public static class ChimeWindows {
    delegate bool EnumProc(IntPtr hWnd, IntPtr lParam);
    [DllImport("user32.dll")] static extern bool EnumWindows(EnumProc cb, IntPtr lParam);
    [DllImport("user32.dll")] static extern bool IsWindowVisible(IntPtr hWnd);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)] static extern int GetWindowText(IntPtr hWnd, StringBuilder s, int n);
    [DllImport("user32.dll")] static extern IntPtr PostMessage(IntPtr hWnd, uint msg, IntPtr w, IntPtr l);
    public static int CloseByTitle(string title) {
        var found = new List<IntPtr>();
        EnumWindows((h, l) => {
            if (IsWindowVisible(h)) {
                var sb = new StringBuilder(256);
                GetWindowText(h, sb, sb.Capacity);
                if (sb.ToString() == title) found.Add(h);
            }
            return true;
        }, IntPtr.Zero);
        foreach (var h in found) PostMessage(h, 0x0010, IntPtr.Zero, IntPtr.Zero);  // WM_CLOSE
        return found.Count;
    }
}
"@
}
$closed = [ChimeWindows]::CloseByTitle("チャイム")
if ($closed -eq 0) {
    Say "2. チャイムの画面：開いていません"
} else {
    Say "2. チャイムの画面：閉じました（$closed 個）"
}

if ($ChimeOnly) { exit 0 }

# ---------- 3. モバイルホットスポット ----------
try {
    $conn = [Windows.Networking.Connectivity.NetworkInformation,Windows.Networking.Connectivity,ContentType=WindowsRuntime]::GetInternetConnectionProfile()
    if ($null -eq $conn) {
        $conn = [Windows.Networking.Connectivity.NetworkInformation,Windows.Networking.Connectivity,ContentType=WindowsRuntime]::GetConnectionProfiles() | Where-Object { $_.GetNetworkConnectivityLevel() -ne "None" } | Select-Object -First 1
    }
    if ($null -eq $conn) {
        Say "3. モバイルホットスポット：ネットワークの接続が見つからないため、確かめられませんでした"
    } else {
        $manager = [Windows.Networking.NetworkOperators.NetworkOperatorTetheringManager,Windows.Networking.NetworkOperators,ContentType=WindowsRuntime]::CreateFromConnectionProfile($conn)
        if ($manager.TetheringOperationalState -eq "On") {
            $op = $manager.StopTetheringAsync()
            for ($i = 0; $i -lt 25; $i++) {
                if ($manager.TetheringOperationalState -ne "On") { break }
                Start-Sleep -Milliseconds 200
            }
            Say "3. モバイルホットスポット：止めました（今の状態：$($manager.TetheringOperationalState)）"
        } else {
            Say "3. モバイルホットスポット：動いていません"
        }
    }
} catch {
    Say "3. モバイルホットスポット：止められませんでした（$($_.Exception.Message)）"
}

# ---------- 4. Epson iProjection ----------
$ipro = @(Get-Process -ErrorAction SilentlyContinue | Where-Object { $_.Path -like "*iProjection*" })
if ($ipro.Count -eq 0) {
    Say "4. Epson iProjection：動いていません"
} else {
    foreach ($p in $ipro) { [void]$p.CloseMainWindow() }
    Start-Sleep -Seconds 3
    $left = @(Get-Process -ErrorAction SilentlyContinue | Where-Object { $_.Path -like "*iProjection*" })
    foreach ($p in $left) { Stop-Process -Id $p.Id -Force -ErrorAction SilentlyContinue }
    Say "4. Epson iProjection：終了しました"
}

if ($NoPrompt) { exit 0 }
Write-Host ""
Write-Host "終わりました。今日このPCを再起動・ログインし直すと、チャイムなどがまた起動します。"
Write-Host "そのときは、チャイムの管理画面で今日を「チャイムなし（講義なし）」にしてください。"
Read-Host "Enter キーで閉じます" | Out-Null
