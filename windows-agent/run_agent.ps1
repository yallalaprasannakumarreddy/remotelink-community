<# Development run with log output in this console (standalone mode, no service):  .\run_agent.ps1 #>
Set-Location (Split-Path -Parent $MyInvocation.MyCommand.Path)
$py = if (Test-Path ".\.venv\Scripts\python.exe") { ".\.venv\Scripts\python.exe" } else { "python" }
& $py -m remotelink_agent --console
