#!/bin/bash
# Installa la versione pubblicata su un Ubuntu virtuale e cattura ogni passo.
set -x
O="$PWD/shots"; shot(){ import -window root "$O/$1.png"; wmctrl -lG; }
via(){ xdotool mousemove 1275 700; }
xdg-user-dirs-update --force; D=$(xdg-user-dir DOWNLOAD); mkdir -p "$D"; echo "$D"
gsettings set org.gnome.desktop.session idle-delay 0
gsettings set org.gnome.desktop.interface gtk-theme Yaru
gsettings set org.gnome.desktop.interface icon-theme Yaru
gsettings set org.gnome.shell favorite-apps "['org.gnome.Nautilus.desktop','org.gnome.Terminal.desktop']"
gsettings set org.gnome.shell welcome-dialog-last-shown-version 99
gnome-shell --x11 > shots/shell.log 2>&1 &
sleep 20; xdotool key Escape; sleep 2; via; shot 00-scrivania
R=https://github.com/walter-esposito/fabcompass/releases
google-chrome --no-first-run --no-default-browser-check --password-store=basic --lang=it --start-maximized "$R/tag/v0.14.1-beta" >/dev/null 2>&1 &
sleep 15; shot 01-pagina; xdotool key End; sleep 5; shot 02-pagina-fondo; pkill chrome; sleep 2
cd "$D"; for f in amd64.deb amd64.AppImage; do curl -sLO "$R/download/v0.14.1-beta/FabCompass_0.14.1-beta_$f"; done; ls -la
nautilus "$D" & sleep 8; via; shot 03-download
wmctrl -c :ACTIVE:; sleep 1
# A: pacchetto .deb dal terminale
gnome-terminal --geometry=100x24 --working-directory="$D"; sleep 6; via; shot 10-terminale
xdotool type --delay 40 'sudo apt install ./FabCompass_0.14.1-beta_amd64.deb'; sleep 1; shot 11-comando
xdotool key Return; sleep 25; shot 12-domanda; xdotool type s; xdotool key Return
for i in $(seq 40); do dpkg -s fab-compass fabcompass 2>/dev/null | grep -q "ok installed" && break; sleep 3; done; sleep 5; shot 13-installato
dpkg -l | grep -i fabcompass; dpkg -l | grep -i fab-compass; ls /usr/share/applications | grep -i fab
wmctrl -c :ACTIVE:; sleep 2; xdotool key Return; sleep 1
xdotool key super; sleep 4; xdotool type --delay 80 fabcompass; sleep 5; via; shot 14-cerca
xdotool key Return; sleep 45; shot 15-aperto
curl -s -m 5 http://127.0.0.1:8000/health; ps aux | grep -i "orcaforge\|fabcompass" | grep -v grep | head
pkill -x orcaforge; pkill -f orcaforge-engine; sleep 6
# B: AppImage, senza aggiungere niente al sistema
dpkg -l | grep -i fuse
chmod +x FabCompass_*.AppImage; (timeout 60 ./FabCompass_0.14.1-beta_amd64.AppImage > "$O/appimage.log" 2>&1; echo "uscita=$?" >> "$O/appimage.log") & sleep 45; shot 20-appimage
curl -s -m 5 http://127.0.0.1:8000/health; tail -20 "$O/appimage.log"
true
