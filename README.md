[README.md](https://github.com/user-attachments/files/36182143/README.md)
# Stop and Go - autonomiczny robot mobilny (Raspberry Pi 4)

> **EN:** A 4-wheel skid-steer robot on a Raspberry Pi 4 that drives forward, slows down and stops in front of obstacles (camera + ultrasonic sensor fusion), autonomously avoids obstacles that don't move away and returns to its original heading. Includes a phone web panel (live video, START/STOP, manual driving), a one-button UI, a flight-recorder style CSV log and several layers of motor safety. Python 3.13, OpenCV, Picamera2, pigpio.

<p align="center">
  <img src="docs/img/robot.jpg" width="38%" alt="Robot przed przeszkodą">
  &nbsp;
  <img src="docs/img/panel_auto.jpg" width="27%" alt="Panel na telefonie">
  &nbsp;
  <img src="docs/img/panel_reczny.png" width="25%" alt="Tryb ręczny">
</p>

## Co potrafi

- **Stop and Go:** jedzie, zwalnia, gdy przeszkoda jest bliżej niż 0,9 m, i staje poniżej 0,35 m. Rusza po 2 s wolnej drogi.
- **Fuzja czujników:** kamera (detektor sylwetek HOG, 2,7-5 m) i sonar HC-SR04 (0,02-2,5 m). Decyduje bliższy pomiar.
- **Omijanie:** gdy przeszkoda nie znika przez 3 s, robot cofa się, szuka sonarem wolnej drogi (najpierw w lewo, potem w prawo), mija przeszkodę i **wraca na pierwotny kierunek**.
- **Panel w przeglądarce telefonu** (`http://<IP-Pi>:8080`):
  - baner stanu, podgląd z kamery na żywo z liniami pokazującymi szerokość robota;
  - START/STOP i tryb ręczny (strzałki działające tylko przy trzymanym palcu);
  - suwaki progów odległości, omijania i kalibracji linii.
- **Jeden przycisk:** krótkie naciśnięcie to START/STOP, przytrzymanie 3-10 s włącza tryb ręczny, przytrzymanie 10 s wyłącza Pi. Zielona dioda ACT na płytce pokazuje stan robota.
- **Czarna skrzynka:** każdy przejazd zapisuje się do CSV, a `plot_run.py` rysuje z niego wykres. Opcjonalnie robot nagrywa klip wideo przy każdym zatrzymaniu.
- **Bezpieczeństwo:**
  - limit PWM 30% dla silników 6 V zasilanych z Li-Po 3S;
  - heartbeat panelu: utrata łączności zatrzymuje robota;
  - watchdog kamery i sonaru;
  - zerowanie pinów przez systemd po każdym zakończeniu programu;
  - robot po starcie zawsze czeka rozbrojony.

![Przejazd z czarnej skrzynki](docs/img/wykres_przejazdu.png)

## Sprzęt

| Element | Model | Uwagi |
|---|---|---|
| Komputer | Raspberry Pi 4 Model B | Raspberry Pi OS Trixie (Debian 13) |
| Kamera | IMX219 (CSI) | 320x240 @ 20 FPS, tryb matrycy 1640x1232, obraz obracany o 180° |
| Czujnik odległości | HC-SR04 | ECHO przez dzielnik 1 kΩ / 2 kΩ (5 V → 3,3 V) |
| Mostki H | 2x BTS7960 | jeden na stronę napędu (skid-steer) |
| Silniki | 4x DC 6 V | po dwa na mostek |
| Zasilanie | Li-Po 3S 11,1 V (12,6 V naładowany) | przetwornica 5 V dla Pi |

### Mapa pinów (numeracja BCM)

| Moduł | Sygnał | Pin fizyczny | GPIO |
|---|---|---|---|
| Lewy BTS7960 | RPWM / LPWM | 33 / 35 | 13 / 19 |
| Lewy BTS7960 | R_EN / L_EN | 15 / 13 | 22 / 27 |
| Prawy BTS7960 | RPWM / LPWM | 32 / 12 | 12 / 18 |
| Prawy BTS7960 | R_EN / L_EN | 16 / 18 | 23 / 24 |
| BTS7960 (oba) | VCC logiki / GND | 1, 17 / 14, 20 | 3,3 V / GND |
| HC-SR04 | VCC / TRIG / ECHO / GND | 2 / 36 / 37 / 39 | 5 V / 16 / 26 (dzielnik!) / GND |
| Przycisk | nóżki | 29 / 30 | 5 / GND |

Pełny schemat jest w [`docs/mapa_pinow.pdf`](docs/mapa_pinow.pdf), a pełna dokumentacja techniczna (40 stron: cele, dobór technologii, sprzęt, algorytmy, moduły, testy) w [`docs/dokumentacja.pdf`](docs/dokumentacja.pdf).

> ⚠️ **ECHO HC-SR04 podaje 5 V.** Bez dzielnika napięcia uszkodzi pin GPIO Raspberry Pi.
> ⚠️ **BTS7960 nie ma zabezpieczenia przed odwrotną polaryzacją.** Przed podłączeniem akumulatora sprawdź biegunowość.

## Instalacja (Raspberry Pi)

```bash
git clone https://github.com/<użytkownik>/stop-and-go-robot.git
cd stop-and-go-robot
bash deploy/install.sh
sudo systemctl start stopandgo
```

`install.sh` instaluje pakiety (OpenCV, Picamera2), buduje **pigpio** ze źródeł (w Trixie nie ma go w apt), dodaje regułę udev dla diody, regułę sudoers wyłącznie dla `systemctl poweroff` oraz usługę systemd z autostartem.

## Użytkowanie

| Co | Jak |
|---|---|
| Start / stop jazdy | krótkie naciśnięcie przycisku albo START / STOP w panelu |
| Tryb ręczny | przytrzymanie przycisku 3-10 s (dioda gaśnie = puść) albo przycisk w panelu |
| Wyłączenie Pi | przytrzymanie przycisku 10 s |
| Nowa wersja kodu | `sudo systemctl restart stopandgo` |
| Log | `journalctl -u stopandgo -f` |
| Wykres ostatniego przejazdu | `cd src && python3 plot_run.py` (wymaga matplotlib) |
| Test PWM (bez akumulatora!) | `sudo systemctl stop stopandgo && cd src && python3 pwm_check.py` |

Ręczne uruchomienie do testów (najpierw zatrzymaj usługę):

```bash
cd src
python3 main.py --headless --stream --no-sonar --no-button   # symulacja silników, bez czujnika i przycisku
python3 main.py --live --headless --stream                   # prawdziwe silniki
```

Flagi: `--live` (prawdziwe silniki, domyślnie symulacja), `--stream [PORT]` (panel), `--token HASŁO` (hasło do panelu), `--clips` (klipy wideo przy zatrzymaniu), `--no-log`, `--snapshot PLIK.jpg`.

## Struktura repozytorium

```
src/
  main.py           pętla główna: czujniki -> fuzja -> stany -> sterowanie -> panel/log
  camera.py         Picamera2 w osobnym wątku, watchdog klatek, obrót 180°
  detector.py       detektor sylwetek HOG w trapezowej strefie przed robotem
  distance.py       odległość z szerokości ramki (model kamery otworkowej)
  sonar.py          HC-SR04 przez pigpio: znaczniki czasu z DMA, mediana z 5 pomiarów
  STATE_MACHINE.py  DRIVING / SLOWING / STOP z histerezą i filtrem zgubionej detekcji
  controller.py     prędkość zależna od odległości
  driver.py         BTS7960 przez pigpio: limit PWM, bezpieczna zmiana kierunku
  avoid.py          omijanie przeszkód z powrotem na pierwotny kierunek
  button.py         jeden przycisk: krótko / 3-10 s / 10 s
  led.py            dioda ACT jako wskaźnik stanu
  web.py            panel WWW: MJPEG, API, heartbeat, tryb ręczny
  guides.py         linie pomocnicze (rzut podłogi na obraz)
  blackbox.py       CSV z każdego przejazdu + klipy wideo
  plot_run.py       wykres przejazdu z CSV
  pwm_check.py      pomiar rzeczywistego PWM na pinach
deploy/             usługi systemd, reguła udev, install.sh
docs/               mapa pinów, dokumentacja, zdjęcia
```

## Znane ograniczenia

- Jeden sonar na środku przodu widzi pas ok. 20 cm przy 0,35 m, a robot ma 40 cm szerokości, więc przeszkody przy narożnikach mogą zostać niezauważone. Planowane rozwiązanie: dwa sonary narożne.
- Robot nie ma enkoderów ani IMU, więc kąty obrotu przy omijaniu są liczone z czasu i są przybliżone.
- Detektor HOG potrzebuje całej sylwetki w kadrze, dlatego bliżej niż ok. 2,7 m polegamy na sonarze.

## Licencja

MIT - patrz [LICENSE](LICENSE).
