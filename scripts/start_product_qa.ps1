param([switch]$Restart)
$ErrorActionPreference = 'Stop'
$repoPath = Split-Path -Parent $PSScriptRoot
$qaEnv = Join-Path $repoPath 'runtime\qa-db.env'
if (-not (Test-Path -LiteralPath $qaEnv)) { throw 'Create the disposable Docker QA database first. See docs/PLAN/24-merge-and-product-completion.md.' }
$pythonPath=Join-Path $repoPath '.venv\Scripts\python.exe'
& $pythonPath (Join-Path $PSScriptRoot 'refresh_qa_connection.py')
if ($LASTEXITCODE -ne 0) { throw 'QA PostgreSQL verification failed; API was not started.' }
$statePath = Join-Path $repoPath 'runtime\product-qa-stack.json'
$previous = if (Test-Path -LiteralPath $statePath) { Get-Content -LiteralPath $statePath -Raw -Encoding utf8 | ConvertFrom-Json } else { $null }
if ($Restart -and $previous) {
    foreach ($procId in @($previous.worker, $previous.api)) {
        $process = Get-CimInstance Win32_Process -Filter "ProcessId = $procId" -ErrorAction SilentlyContinue
        if ($process -and $process.CommandLine -match 'uvicorn|report_qa.worker.runner') { & taskkill.exe /PID $procId /T /F | Out-Null }
    }
}
foreach ($line in Get-Content -LiteralPath (Join-Path $repoPath '.env') -Encoding utf8) {
    if ($line -match '^([A-Z0-9_]+)=(.*)$') { [Environment]::SetEnvironmentVariable($Matches[1],$Matches[2],'Process') }
}
foreach ($line in Get-Content -LiteralPath $qaEnv -Encoding utf8) { if ($line -match '^DATABASE_URL=(.*)$') { $env:DATABASE_URL=$Matches[1] } }
$qaUri = [Uri]$env:DATABASE_URL
if ($qaUri.Host -ne '127.0.0.1' -or $qaUri.AbsolutePath -ne '/sourcelens_qa') { throw 'QA is restricted to the disposable localhost database.' }
$env:PYTHONUTF8='1'
$env:PYTHONPATH=Join-Path $repoPath 'services\backend\src'
$env:REPORT_QA_RUNTIME_DIR=Join-Path $repoPath 'runtime\product-qa'
$env:AUTH_COOKIE_SECURE='false'
$env:WEB_ORIGINS='http://127.0.0.1:4173,http://localhost:4173'
$env:SOURCELENS_WORKER_ID='product-qa'
$env:VITE_API_URL='http://127.0.0.1:8000'
$env:VITE_AUTH_REQUIRED='true'
$logPath=Join-Path $repoPath 'runtime\logs\product-qa'
New-Item -ItemType Directory -Path $logPath -Force | Out-Null
$pythonPath=Join-Path $repoPath '.venv\Scripts\python.exe'
$api=Start-Process -FilePath $pythonPath -ArgumentList '-m','uvicorn','report_qa.api.main:app','--host','127.0.0.1','--port','8000' -WorkingDirectory $repoPath -WindowStyle Hidden -RedirectStandardOutput (Join-Path $logPath 'api.out.log') -RedirectStandardError (Join-Path $logPath 'api.err.log') -PassThru
$worker=Start-Process -FilePath $pythonPath -ArgumentList '-m','report_qa.worker.runner' -WorkingDirectory $repoPath -WindowStyle Hidden -RedirectStandardOutput (Join-Path $logPath 'worker.out.log') -RedirectStandardError (Join-Path $logPath 'worker.err.log') -PassThru
$webProcess = if ($previous) { Get-Process -Id $previous.web -ErrorAction SilentlyContinue } else { $null }
if (-not $webProcess) {
    $nodePath=(Get-Command node.exe).Source
    $webProcess=Start-Process -FilePath $nodePath -ArgumentList 'node_modules/vite/bin/vite.js','--host','127.0.0.1','--port','4173' -WorkingDirectory (Join-Path $repoPath 'apps\web') -WindowStyle Hidden -RedirectStandardOutput (Join-Path $logPath 'web.out.log') -RedirectStandardError (Join-Path $logPath 'web.err.log') -PassThru
}
@{api=$api.Id;worker=$worker.Id;web=$webProcess.Id;database='disposable local PostgreSQL QA';storage=$env:STORAGE_BACKEND;runtime=$env:REPORT_QA_RUNTIME_DIR} | ConvertTo-Json | Set-Content -LiteralPath $statePath -Encoding utf8
Write-Output 'QA web: http://127.0.0.1:4173 | API: http://127.0.0.1:8000'
Write-Output 'Database: disposable localhost PostgreSQL; storage/provider: configured adapters. Live Supabase is unchanged.'
