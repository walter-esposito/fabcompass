# Installa la versione pubblicata su un Windows virtuale e cattura ogni passo.
$ErrorActionPreference = 'Continue'
Add-Type -AssemblyName System.Drawing, System.Windows.Forms, UIAutomationClient, UIAutomationTypes
Add-Type @'
using System; using System.Runtime.InteropServices;
public static class U {
  [DllImport("user32.dll")] public static extern bool SetProcessDPIAware();
  [DllImport("user32.dll")] public static extern bool SetCursorPos(int x,int y);
  [DllImport("user32.dll")] public static extern void mouse_event(uint f,int x,int y,uint d,IntPtr e);
  [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr h);
  [DllImport("kernel32.dll")] public static extern ushort GetUserDefaultUILanguage();
}
'@
[void][U]::SetProcessDPIAware()
New-Item -ItemType Directory -Force shots | Out-Null; $O = (Resolve-Path shots).Path
"lingua: $([U]::GetUserDefaultUILanguage())"
try { Set-DisplayResolution -Width 1280 -Height 720 -Force -ErrorAction Stop } catch { "risoluzione: $_" }
Start-Sleep 3
function Shot($n) {
  $b = [Windows.Forms.Screen]::PrimaryScreen.Bounds
  $i = New-Object Drawing.Bitmap $b.Width, $b.Height
  $g = [Drawing.Graphics]::FromImage($i); $g.CopyFromScreen(0, 0, 0, 0, $i.Size); $i.Save("$O\$n.png"); $g.Dispose(); $i.Dispose()
  "--- $n $($b.Width)x$($b.Height)"
}
$root = [Windows.Automation.AutomationElement]::RootElement; $all = [Windows.Automation.Condition]::TrueCondition
function Wins { $root.FindAll('Children', $all) }
function Dump($w) {
  foreach ($e in $w.FindAll('Descendants', $all)) { $c = $e.Current; if ($c.Name) { $r = $c.BoundingRectangle; "   $($c.ControlType.ProgrammaticName) [$($c.Name -replace '\s+',' ')] $([int]($r.X+$r.Width/2)),$([int]($r.Y+$r.Height/2)) on=$($c.IsEnabled)" } }
}
function Tops { foreach ($w in Wins) { $c = $w.Current; "  win [$($c.Name)] $($c.ClassName) $((Get-Process -Id $c.ProcessId -ea 0).ProcessName) $($c.BoundingRectangle)" } }
function Premi($e) { $r = $e.Current.BoundingRectangle; $x = [int]($r.X + $r.Width / 2); $y = [int]($r.Y + $r.Height / 2); [void][U]::SetCursorPos($x, $y); Start-Sleep -m 300; [U]::mouse_event(2, 0, 0, 0, [IntPtr]::Zero); [U]::mouse_event(4, 0, 0, 0, [IntPtr]::Zero); "   premuto [$($e.Current.Name)] $x,$y" }
function Via { [void][U]::SetCursorPos(1279, 400) }
Get-Process ServerManager -ea 0 | Stop-Process -Force
reg add HKLM\SOFTWARE\Policies\Microsoft\Windows\System /v EnableSmartScreen /t REG_DWORD /d 1 /f
reg add HKLM\SOFTWARE\Policies\Microsoft\Windows\System /v ShellSmartScreenLevel /t REG_SZ /d Warn /f
reg add HKLM\SOFTWARE\Microsoft\Windows\CurrentVersion\Explorer /v SmartScreenEnabled /t REG_SZ /d Warn /f
Get-Process explorer -ea 0 | Stop-Process -Force; Start-Sleep 5
if (-not (Get-Process explorer -ea 0)) { Start-Process explorer.exe; Start-Sleep 5 }
(New-Object -ComObject Shell.Application).MinimizeAll(); Start-Sleep 2; Via; Shot '00-desktop'; Tops
$dir = "$env:USERPROFILE\Downloads"; New-Item -ItemType Directory -Force $dir | Out-Null
$exe = "$dir\FabCompass_0.14.1-beta_x64-setup.exe"
$url = 'https://github.com/walter-esposito/fabcompass/releases/download/v0.14.1-beta/FabCompass_0.14.1-beta_x64-setup.exe'
curl.exe -sL -o $exe $url
Set-Content $exe -Stream Zone.Identifier -Value "[ZoneTransfer]`r`nZoneId=3`r`nHostUrl=$url"
Start-Process msedge '--no-first-run --no-default-browser-check --start-maximized --lang=it https://github.com/walter-esposito/fabcompass/releases/tag/v0.14.1-beta'
Start-Sleep 15; Shot '01-pagina'; [Windows.Forms.SendKeys]::SendWait('{END}'); Start-Sleep 5; Shot '02-pagina-fondo'
Get-Process msedge -ea 0 | Stop-Process -Force; Start-Sleep 2
Start-Process explorer.exe "/select,`"$exe`""; Start-Sleep 7; Via; Shot '03-download'
foreach ($w in Wins) { if ($w.Current.ClassName -eq 'CabinetWClass') { Dump $w | Select-String 'FabCompass' } }
Start-Process explorer.exe "`"$exe`""; Start-Sleep 12; Shot '04-smartscreen'; Tops
function Trova($nomi) { foreach ($w in Wins) { foreach ($e in $w.FindAll('Descendants', $all)) { if ($nomi -contains $e.Current.Name) { return $e } } } }
$m = Trova @('More info', 'Ulteriori informazioni')
if ($m) { Premi $m; Start-Sleep 2; Shot '05-esegui'; $r = Trova @('Run anyway', 'Esegui comunque'); if ($r) { Premi $r }; Start-Sleep 6 } else { 'SmartScreen non trovato' }
for ($k = 1; $k -le 60; $k++) {
  $w = Wins | Where-Object { (Get-Process -Id $_.Current.ProcessId -ea 0).ProcessName -like 'FabCompass_*' -and $_.Current.ClassName -eq '#32770' } | Select-Object -First 1
  if (-not $w) { "nessuna finestra di installazione ($k)"; if ($k -gt 3) { break }; Start-Sleep 5; continue }
  try { [void][U]::SetForegroundWindow([IntPtr]$w.Current.NativeWindowHandle) } catch {}
  $b = $w.FindAll('Descendants', $all) | Where-Object { $_.Current.AutomationId -eq '1' } | Select-Object -First 1
  if (-not $b -or -not $b.Current.IsEnabled) { if (-not $fatto) { $fatto = 1; Start-Sleep 4; Shot '19-installa' }; Start-Sleep 3; continue }
  Via; Start-Sleep 1; Shot ('1{0}-passo' -f [math]::Min($k, 99)); Dump $w; Premi $b; Start-Sleep 4
}
Start-Sleep 45; Via; Shot '90-aperto'; Tops
Get-ChildItem "$env:USERPROFILE\Desktop", "$env:APPDATA\Microsoft\Windows\Start Menu\Programs" -ea 0 | Select-Object FullName
exit 0
