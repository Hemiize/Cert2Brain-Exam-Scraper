# Serve the exam site from this PC on the home network (stand-in while the home server is off).
# Stop with Ctrl-C.
param([int]$Port = 8090)
$ip = (Get-NetIPAddress -AddressFamily IPv4 | Where-Object { $_.IPAddress -like '192.168.2.*' } | Select-Object -First 1).IPAddress
# Windows Firewall blocks inbound for the Python 3.14 install but allows the uv Python 3.11.
$py = "$env:APPDATA\uv\python\cpython-3.11.15-windows-x86_64-none\python.exe"
if (-not (Test-Path $py)) { $py = 'python' }
# A server left over from a closed tab would share the port (SO_REUSEADDR) and take requests, so stop it first.
Get-CimInstance Win32_Process -Filter "Name='python.exe'" |
    Where-Object { $_.CommandLine -like '*http.server*c2b-site*' } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force }
Write-Host "Exam site: http://${ip}:$Port/  (Ctrl-C to stop)"
& $py -u -m http.server $Port --bind $ip --directory "$PSScriptRoot\c2b-site"
