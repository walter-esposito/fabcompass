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
ls /usr/share/backgrounds
for k in picture-uri picture-uri-dark; do gsettings set org.gnome.desktop.background $k file:///usr/share/backgrounds/warty-final-ubuntu.png; done
gsettings set org.gnome.desktop.interface font-name 'Ubuntu 11'
gsettings set org.gnome.nautilus.icon-view default-zoom-level 'large'
sudo hostname ubuntu; echo '127.0.0.1 ubuntu' | sudo tee -a /etc/hosts
gnome-shell --x11 > shots/shell.log 2>&1 &
sleep 20; xdotool key Escape; sleep 2; via; shot 00-scrivania
R=https://github.com/walter-esposito/fabcompass/releases
google-chrome --no-first-run --no-default-browser-check --password-store=basic --lang=it --disable-features=Translate,TranslateUI --start-maximized "$R/tag/v0.14.1-beta" >/dev/null 2>&1 &
sleep 40; shot 01-pagina; xdotool mousemove 700 500; xdotool key End; sleep 5; xdotool key End; sleep 5; shot 02-pagina-fondo; pkill chrome; sleep 2
cd "$D"; for f in amd64.deb; do curl -sLO "$R/download/v0.14.1-beta/FabCompass_0.14.1-beta_$f"; done; ls -la
nautilus "$D" & sleep 8; via; shot 03-download
wmctrl -c :ACTIVE:; sleep 1
# A: pacchetto .deb dal terminale
gnome-terminal --geometry=100x24 --working-directory="$HOME"; sleep 6; via; shot 10-terminale
xdotool type --delay 40 'sudo apt install ~/Scaricati/FabCompass_0.14.1-beta_amd64.deb'; sleep 1; shot 11-comando
xdotool key Return; sleep 25; shot 12-domanda;
for i in $(seq 40); do dpkg -s fab-compass fabcompass 2>/dev/null | grep -q "ok installed" && break; sleep 3; done; sleep 5; shot 13-installato
dpkg -l | grep -i fabcompass; dpkg -l | grep -i fab-compass; ls /usr/share/applications | grep -i fab
wmctrl -c :ACTIVE:; sleep 2; xdotool key Return; sleep 1
xdotool key super; sleep 4; xdotool type --delay 80 fabcompass; sleep 5; via; shot 14-cerca
xdotool key Return; sleep 45; shot 15-aperto
xdotool key Escape; sleep 1; xdotool mousemove 1116 126 click 1; sleep 4; via; sleep 1; shot 16-inizio
true
