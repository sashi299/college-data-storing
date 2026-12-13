# Firewall for the lab PC (run elevated). Opens ONLY HTTPS/443 to the lab
# subnet on the Private/Domain profile. Streamlit port 8501 stays closed
# to the LAN because Streamlit binds to 127.0.0.1 behind Caddy.
# Usage: powershell -ExecutionPolicy Bypass -File scripts\configure_firewall_lab.ps1 -LabSubnet 192.168.10.0/24
param([Parameter(Mandatory = $true)][string]$LabSubnet)
$ErrorActionPreference = "Stop"
if ($LabSubnet -notmatch '^\d{1,3}(\.\d{1,3}){3}/\d{1,2}$') { throw "LabSubnet must be CIDR like 192.168.10.0/24" }

Remove-NetFirewallRule -DisplayName "AITAM Dashboard HTTPS (lab subnet)" -ErrorAction SilentlyContinue
New-NetFirewallRule -DisplayName "AITAM Dashboard HTTPS (lab subnet)" `
    -Direction Inbound -Action Allow -Protocol TCP -LocalPort 443 `
    -RemoteAddress $LabSubnet -Profile Domain,Private `
    -Description "Caddy HTTPS to localhost Streamlit. Lab subnet only; never internet."

# Defensive: ensure the raw Streamlit port is never opened to the LAN.
Remove-NetFirewallRule -DisplayName "AITAM Streamlit 8501 (must not exist)" -ErrorAction SilentlyContinue
Write-Output "Allowed TCP 443 from $LabSubnet (Domain/Private). Port 8501 remains closed to the LAN."
Write-Output "Verify: Get-NetFirewallRule -DisplayName 'AITAM Dashboard HTTPS (lab subnet)'"
