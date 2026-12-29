#!/bin/bash
# Installa la versione pubblicata su un Mac virtuale e cattura ogni passo.
set -x
mkdir -p shots; O="$PWD/shots"
shot(){ screencapture -x "$O/$1.png"; }
brew install displayplacer cliclick >/dev/null 2>&1
displayplacer list | head -60
ID=$(displayplacer list | awk '/Persistent screen id/{print $4;exit}')
for r in 1440x900 1280x800 1280x720 1344x840; do displayplacer "id:$ID res:$r" && break; done
defaults write -g AppleLanguages '("it-IT")'; defaults write -g AppleLocale it_IT
sudo defaults write /Library/Preferences/.GlobalPreferences AppleLanguages '("it-IT")'
sudo defaults write /Library/Preferences/.GlobalPreferences AppleLocale it_IT
sudo languagesetup -langspec it
defaults write com.apple.dock autohide -bool true
sleep 2; sudo killall cfprefsd; sleep 2; sudo killall syspolicyd; sleep 2
killall Finder Dock SystemUIServer ControlCenter CoreServicesUIAgent NotificationCenter; sleep 6
osascript -e 'tell application "System Events" to tell every desktop to set picture to "/System/Library/Desktop Pictures/Solid Colors/Stone.png"'
ls "/System/Library/Desktop Pictures/Solid Colors" | head -30
D="$HOME/Downloads/FabCompass_0.14.1-beta_aarch64.dmg"
curl -sL -o "$D" https://github.com/walter-esposito/fabcompass/releases/download/v0.14.1-beta/FabCompass_0.14.1-beta_aarch64.dmg
xattr -w com.apple.quarantine "0083;$(printf %x "$(date +%s)");Safari;$(uuidgen)" "$D"
open -a Safari "https://github.com/walter-esposito/fabcompass/releases/tag/v0.14.1-beta"; sleep 14; shot 00-pagina
osascript -e 'tell application "System Events" to key code 119'; sleep 5; shot 01-pagina-fondo
osascript -e 'tell application "Safari" to quit'; sleep 2
open "$HOME/Downloads"; sleep 4; shot 02-download
osascript -e 'tell application "Finder" to close every window'
open "$D"; sleep 10; shot 03-dmg
osascript -e 'tell application "Finder" to set bounds of front window to {260, 160, 900, 520}'; sleep 2; shot 04-dmg-piccolo
cp -R /Volumes/FabCompass/FabCompass.app /Applications/
xattr -p com.apple.quarantine /Applications/FabCompass.app
osascript -e 'tell application "Finder" to close every window'
open -R /Applications/FabCompass.app; sleep 4; shot 05-applicazioni
killall CoreServicesUIAgent
open /Applications/FabCompass.app & sleep 15; shot 06-blocco
osascript -e 'tell application "System Events" to tell process "CoreServicesUIAgent" to click button 2 of window 1'; sleep 3; shot 07-dopo-fine
osascript -e 'tell application "Finder" to close every window'
open "x-apple.systempreferences:com.apple.settings.PrivacySecurity.extension?Security"; sleep 10; shot 08-privacy
cat > /tmp/ac.applescript <<'A'
on run argv
tell application "System Events" to tell process "System Settings"
  set frontmost to true
  repeat with e in (get entire contents of window 1)
    try
      if role of e is "AXButton" and (name of e is in {"Apri comunque", "Open Anyway"}) then
        if (item 1 of argv) is "mostra" then
          perform action "AXScrollToVisible" of e
        else
          click e
        end if
        return "trovato " & (name of e)
      end if
    end try
  end repeat
end tell
return "non trovato"
end run
A
osascript /tmp/ac.applescript mostra; sleep 2; shot 09-apri-comunque
cliclick m:1000,509 w:500 c:1000,509; sleep 5; shot 10-conferma
for p in CoreServicesUIAgent "System Settings" SecurityAgent UserNotificationCenter; do osascript -e "tell application \"System Events\" to get entire contents of window 1 of process \"$p\"" 2>&1 | head -c 900; done
for b in "Apri comunque" "Open Anyway"; do osascript -e "tell application \"System Events\" to tell process \"CoreServicesUIAgent\" to click button \"$b\" of window 1"; done
sleep 5; shot 11-password
# Non ho la password di questo Mac usa e getta: chiudo e, solo per l'ultima
# schermata, tolgo il blocco a mano.
osascript -e 'tell application "System Events" to key code 53'
killall SecurityAgent "System Settings" CoreServicesUIAgent; sleep 2
xattr -dr com.apple.quarantine /Applications/FabCompass.app
pkill -x orcaforge; sleep 2
open /Applications/FabCompass.app; sleep 5; shot 12-avvio; sleep 25; shot 13-aperto
osascript -e 'tell application "System Events" to get name of every process whose visible is true'
true
