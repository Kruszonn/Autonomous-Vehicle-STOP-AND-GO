#!/usr/bin/env bash
# Instalacja robota Stop and Go na Raspberry Pi 4 (Raspberry Pi OS Trixie).
# Użycie (z katalogu repozytorium):   bash deploy/install.sh
# Skrypt NIE uruchamia silników - instaluje zależności i usługi, robot startuje rozbrojony.
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SRC="$REPO/src"
USER_NAME="$(id -un)"

echo "== Repozytorium: $REPO, użytkownik: $USER_NAME"

echo "== 1/5 Pakiety systemowe (OpenCV, Picamera2, NumPy, narzędzia do budowy)"
sudo apt update
sudo apt install -y python3-opencv python3-picamera2 python3-numpy python3-venv git build-essential

echo "== 2/5 pigpio (w Trixie brak pakietu w apt - budowa ze źródeł)"
if ! command -v pigpiod >/dev/null 2>&1; then
    TMP="$(mktemp -d)"
    git clone --depth 1 https://github.com/joan2937/pigpio.git "$TMP/pigpio"
    make -C "$TMP/pigpio" -j4
    sudo make -C "$TMP/pigpio" install || echo "(błąd instalacji modułu Pythona pigpio - ignorowany, kopiujemy plik niżej)"
    sudo ldconfig
    cp "$TMP/pigpio/pigpio.py" "$SRC/pigpio.py"
else
    echo "pigpiod już zainstalowany"
    if [ ! -f "$SRC/pigpio.py" ]; then
        TMP="$(mktemp -d)"
        git clone --depth 1 https://github.com/joan2937/pigpio.git "$TMP/pigpio"
        cp "$TMP/pigpio/pigpio.py" "$SRC/pigpio.py"
    fi
fi
sudo cp "$REPO/deploy/pigpiod.service" /etc/systemd/system/

echo "== 3/5 Dioda ACT dostępna bez sudo (reguła udev)"
sudo cp "$REPO/deploy/99-robot-led.rules" /etc/udev/rules.d/
sudo udevadm control --reload
sudo udevadm trigger --action=change --subsystem-match=leds || true

echo "== 4/5 Wyłączanie Pi przytrzymaniem przycisku (sudoers tylko dla 'systemctl poweroff')"
echo "$USER_NAME ALL=(root) NOPASSWD: /usr/bin/systemctl poweroff" | sudo tee /etc/sudoers.d/robot-poweroff >/dev/null
sudo chmod 440 /etc/sudoers.d/robot-poweroff
sudo visudo -c

echo "== 5/5 Usługa robota (autostart, robot czeka rozbrojony na przycisk)"
sed -e "s#__USER__#$USER_NAME#" -e "s#__SRC__#$SRC#" "$REPO/deploy/stopandgo.service" \
    | sudo tee /etc/systemd/system/stopandgo.service >/dev/null
sudo systemctl daemon-reload
sudo systemctl enable --now pigpiod
sudo systemctl enable stopandgo

echo
echo "Gotowe. Uruchom robota:      sudo systemctl start stopandgo"
echo "Log na żywo:                 journalctl -u stopandgo -f"
echo "Panel w przeglądarce:        http://$(hostname -I | awk '{print $1}'):8080"
