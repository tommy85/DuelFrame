param(
    [Parameter(Mandatory=$true)][string]$App,
    [Parameter(Mandatory=$true)][string]$OutDir
)
# Exercise the actual Windows Forms activity view without starting a listener,
# sending input, changing settings or opening the game.
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Windows.Forms
[Windows.Forms.Application]::EnableVisualStyles()
$assembly = [Reflection.Assembly]::LoadFrom($App)
$type = $assembly.GetType('DuelFrame.Studio')
$flags = [Reflection.BindingFlags]'NonPublic, Instance'
function Read-Field([string]$Name) { $type.GetField($Name,$flags).GetValue($studio) }
function Set-TestField([string]$Name,[object]$Value) { $type.GetField($Name,$flags).SetValue($studio,$Value) }
function Invoke-Studio([string]$Name) { $type.GetMethod($Name,$flags).Invoke($studio,@()) }
function Write-TestLine([string]$Line) {
    $type.GetMethod('ClientLine',$flags).Invoke($studio,@(('12:34:56 ' + $Line),$false))
}
function Save-TestView($Window,[string]$Name) {
    [Windows.Forms.Application]::DoEvents()
    $image = New-Object Drawing.Bitmap($Window.Width,$Window.Height)
    try {
        $Window.DrawToBitmap($image,([Drawing.Rectangle]::new(0,0,$Window.Width,$Window.Height)))
        $image.Save((Join-Path $folder $Name),[Drawing.Imaging.ImageFormat]::Png)
    } finally { $image.Dispose() }
}
$settings = $type.GetField('SettingsFile',[Reflection.BindingFlags]'NonPublic, Static')
$original = $settings.GetValue($null)
foreach($lang in 'zh','en') {
    $folder = Join-Path $OutDir $lang
    [IO.Directory]::CreateDirectory($folder) | Out-Null
    $studio = $null
    $worker = New-Object Diagnostics.Process
    $testProfilePath = [IO.Path]::GetTempFileName()
    try {
        # The constructor sets both captions and the language selector.
        # Keep the test profile active for the whole lifetime of the form.
        [IO.File]::WriteAllText($testProfilePath, (@{English=($lang -eq 'en')} | ConvertTo-Json -Compress))
        $settings.SetValue($null,$testProfilePath)
        $studio = [Activator]::CreateInstance($type)
        if ((Read-Field prefs).English -ne ($lang -eq 'en') -or
            (Read-Field language).SelectedIndex -ne [int]($lang -eq 'en')) {
            throw 'Incorrect startup language'
        }
        Set-TestField child $worker
        Set-TestField running $folder
        Set-TestField logPath (Join-Path $folder 'client.log')
        Set-TestField stopFile (Join-Path $folder 'no-stop')
        $studio.StartPosition = 'Manual'
        $studio.Location = New-Object Drawing.Point(-3000,0)
        $studio.Show()
        Write-TestLine 'opening {"game":2,"mode":"room","output":"mouse","continuous":true}'
        Write-TestLine 'prepared {"game":2,"id":"01234567"}'
        Write-TestLine 'waiting for rematch'
        Write-TestLine 'board {"turn":2,"mine":false,"own":8000,"other":7700,"requests":264,"decisions":15,"phase":2}'
        Write-TestLine 'observing {"seq":264,"start":true}'
        Write-TestLine 'public {"action":"RunSpSummon","mine":false,"link":0,"card":0}'
        Write-TestLine 'prompt {"seq":266,"window":"WaitInput","kind":5,"count":2}'
        Write-TestLine 'decision {"seq":266,"window":"WaitInput","kind":5,"count":2,"row":2,"api":"pass","answers":1,"ms":87,"wait_ms":63,"decisions":16,"sdk":14}'
        Write-TestLine 'window paused'
        if (-not (Read-Field paused)) { throw 'Missing pause' }
        Write-TestLine 'window resumed'
        if (Read-Field paused) { throw 'Missing resume' }
        Write-TestLine 'button pressed {"captured_ms":64}'
        Write-TestLine 'click {"kind":"SELECT_LIST","s":0.28,"ok":true}'
        Write-TestLine 'receipt {"seq":266,"status":"matched","ms":363}'
        Write-TestLine 'prompt {"seq":267,"window":"WaitInput","kind":7,"count":5}'
        Write-TestLine 'decision {"seq":267,"window":"WaitInput","kind":7,"count":5,"row":3,"api":"target","answers":0,"ms":12,"decisions":17,"sdk":14,"mine":true,"zone":2,"slot":0,"op":12}'
        Write-TestLine 'receipt {"seq":267,"status":"advanced","ms":216}'
        Write-TestLine 'complete {"frames":268,"decisions":17,"sdk":14,"outcome":{"result":"Win","finish":4},"shadow":{"through_end":true,"questions":22,"rows":126}}'
        Invoke-Studio OpenActivity
        [Windows.Forms.Application]::DoEvents()
        $view = Read-Field viewer
        $transcript = Read-Field transcript
        $summary = (Read-Field console).Text
        $before = $transcript.Text
        if ($before.Length -le $summary.Length -or $before -notmatch '363' -or $before -notmatch '87' -or $before -notmatch '64') {
            throw 'No action details'
        }
        if ($before -match 'Traceback|System\.|SELECT_LIST|WaitInput|\{"' -or
            ($lang -eq 'en' -and ($before -match '[\u4e00-\u9fff]' -or $summary -notmatch 'Pass|Surrender')) -or
            ($lang -eq 'zh' -and $before -match 'No new SDK|Game submission')) { throw 'Unexpected text' }
        Save-TestView $view 'viewer.png'
        Save-TestView $studio 'summary.png'
        (Read-Field query).Text = '#266'
        if ($transcript.Text -notmatch '#266' -or $transcript.Text -match '#267') { throw 'Filter failed' }
        $frameFile = Join-Path $folder '20261228-013456-01234567.steps.jsonl'
        $events = @(
            '{"event":"input","seq":266,"time_ns":1800000000000000000,"request":{"frame":{"board":{"turn":1,"turn_player":1,"phase":2,"my_player":0,"lp":[8000,7700]}},"events":[]},"options":[{"window":"WaitInput","kind":4,"api":"command","row":1,"mine":true,"zone":13,"slot":1,"op":3,"card":123},{"window":"WaitInput","kind":4,"api":"pass","row":2,"card":123}]}',
            '{"event":"output","seq":266,"index":1,"ms":87,"sdk":{"answers":1,"batches":[{"messages":["100001000000000000000000"],"response":"ffffffff"}]}}',
            '{"event":"control","seq":266,"action":"click","data":{"kind":"SELECT_LIST","ok":true},"frames":[266]}',
            '{"event":"receipt","seq":267,"data":{"seq":267,"ms":363,"status":"matched"},"frames":[266,267]}',
            '{"event":"input","seq":268,"request":{"frame":{"board":{"turn":1,"turn_player":1,"phase":2,"my_player":0,"lp":[8000,7700]}},"events":[]},"options":[]}'
        )
        [IO.File]::WriteAllLines($frameFile,$events,[Text.Encoding]::UTF8)
        Invoke-Studio ShowFrames
        [Windows.Forms.Application]::DoEvents()
        $frames = $view.OwnedForms[0]
        $body = @($frames.Controls | Where-Object {$_ -is [Windows.Forms.TextBox]})[0]
        $check = @($frames.Controls | Where-Object {$_ -is [Windows.Forms.CheckBox]})[0]
        if ($body.Text -notmatch 'ffffffff' -or $body.Text -notmatch 'MD #123' -or $body.Text -notmatch '363') {
            throw ('Incomplete frame view ' + $body.Text)
        }
        Save-TestView $frames 'frames.png'
        $check.Checked = $true
        if ($body.Text -notmatch '"request"' -or $body.Text -notmatch '100001000000000000000000') {
            throw 'Missing raw log'
        }
        $check.Checked = $false
        $spinner = @($frames.Controls | Where-Object {$_ -is [Windows.Forms.NumericUpDown]})[0]
        $spinner.Value = 268
        if ($body.Text -match 'ffffffff' -or $body.Text -notmatch '7700') {throw 'Stale frame output'}
        $frames.Close()
        (Read-Field includeDetails).Checked = $false
        if ($transcript.Text -match '0.28' -or $transcript.Text -notmatch '363') { throw 'Summary filter failed' }
        (Read-Field query).Text = ''
        (Read-Field follow).Checked = $false
        $frozen = $transcript.Text
        Write-TestLine 'window paused'
        if ($transcript.Text -ne $frozen) { throw 'Scroll pause failed' }
        (Read-Field follow).Checked = $true
        if ($transcript.Text -eq $frozen) { throw 'Caught-up view failed' }
        if ((Get-Content -Raw (Join-Path $folder diagnostic.log)) -match 'Exception') { throw 'Rendering failure' }
        Write-Output "$lang detail, summary, search, paused scrolling, catch-up and receipt checks passed"
        # Deliver WM_HOTKEY only to this instance's own hidden window.
        # No DoEvents below. The Forms thread stays blocked until the
        # independent listener has created the local stop file.
        Invoke-Studio ArmStopKey
        try {
            if (-not (Read-Field stopKeyActive)) { throw 'F8 registration failed' }
            $listener = Read-Field hotkey
            $post = $type.GetMethod('PostMessage',[Reflection.BindingFlags]'NonPublic, Static')
            if (-not $post.Invoke($null,@($listener.Handle,0x0312,[IntPtr]0x4446,[IntPtr]0))) {
                throw 'Could not post test shortcut'
            }
            $flag = Read-Field stopFile
            $timer = [Diagnostics.Stopwatch]::StartNew()
            while (-not [IO.File]::Exists($flag) -and $timer.ElapsedMilliseconds -lt 5000) {
                [Threading.Thread]::Sleep(5)
            }
            if (-not [IO.File]::Exists($flag) -or [IO.File]::ReadAllText($flag) -ne 'hotkey') {
                throw 'No stop file while the UI thread was blocked'
            }
            Write-Output "$lang F8 reached stop file during UI block in $($timer.ElapsedMilliseconds) ms"
        } finally {
            Invoke-Studio ReleaseStopKey
        }
    } finally {
        try {
            if ($null -ne $studio) {
                try {
                    Invoke-Studio StopProgress
                    Set-TestField child $null
                } finally { $studio.Dispose() }
            }
        } finally {
            try { $worker.Dispose() }
            finally {
                try { $settings.SetValue($null,$original) }
                finally { [IO.File]::Delete($testProfilePath) }
            }
        }
    }
}
