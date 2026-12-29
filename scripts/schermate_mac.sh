#!/bin/bash
# Installa la versione pubblicata su un Mac virtuale e cattura ogni passo.
set -x
mkdir -p shots; O="$PWD/shots"
shot(){ screencapture -x "$O/$1.png"; }
sw_vers; csrutil status; spctl --status
defaults write -g AppleLanguages '("it-IT")'; defaults write -g AppleLocale it_IT
defaults write com.apple.dock autohide -bool true
killall Finder Dock SystemUIServer CoreServicesUIAgent NotificationCenter cfprefsd; sleep 6
D="$HOME/Downloads/FabCompass_0.14.1-beta_aarch64.dmg"
curl -sL -o "$D" https://github.com/walter-esposito/fabcompass/releases/download/v0.14.1-beta/FabCompass_0.14.1-beta_aarch64.dmg
xattr -w com.apple.quarantine "0083;$(printf %x "$(date +%s)");Safari;$(uuidgen)" "$D"
shot 00-scrivania
open "$HOME/Downloads"; sleep 4; shot 01-download
open "$D"; sleep 10; shot 02-dmg
ls /Volumes; V=$(ls -d /Volumes/FabCompass* | head -1)
osascript -e "tell application \"Finder\" to duplicate item \"FabCompass.app\" of (POSIX file \"$V\" as alias) to folder \"Applications\" of startup disk with replacing" || cp -R "$V/FabCompass.app" /Applications/
sleep 3; xattr -l /Applications/FabCompass.app
xattr -p com.apple.quarantine /Applications/FabCompass.app || xattr -w com.apple.quarantine "0083;$(printf %x "$(date +%s)");Safari;$(uuidgen)" /Applications/FabCompass.app
osascript -e 'tell application "Finder" to close every window'
open -R /Applications/FabCompass.app; sleep 4; shot 03-applicazioni
(open /Applications/FabCompass.app; echo "open=$?") & sleep 15; shot 04-blocco
osascript -e 'tell application "System Events" to get name of every process whose visible is true'
osascript -e 'tell application "System Events" to tell process "CoreServicesUIAgent" to get entire contents of window 1'
osascript -e 'tell application "System Events" to key code 53'; sleep 2; shot 05-dopo-esc
open "x-apple.systempreferences:com.apple.settings.PrivacySecurity.extension?Security"; sleep 12; shot 06-privacy
osascript -e 'tell application "System Events" to tell process "System Settings" to get entire contents of window 1' | head -c 6000
for i in 1 2 3; do osascript -e 'tell application "System Events" to key code 121'; sleep 1; done; shot 07-privacy-giu
killall "System Settings"; killall CoreServicesUIAgent; sleep 2
# Solo per la schermata finale: su questo Mac usa e getta tolgo il blocco a mano.
xattr -dr com.apple.quarantine /Applications/FabCompass.app
osascript -e 'tell application "Finder" to close every window'
open /Applications/FabCompass.app; sleep 12; shot 08-avvio; sleep 25; shot 09-aperto
true
