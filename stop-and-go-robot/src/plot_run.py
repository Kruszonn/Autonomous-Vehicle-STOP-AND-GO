"""Wykres przejazdu z czarnej skrzynki.
Użycie:  python3 plot_run.py              -> najnowszy plik z logs/
         python3 plot_run.py logs/run_X.csv
"""
import csv
import glob
import os
import sys

import matplotlib
matplotlib.use("Agg")                     # bez okna - zapis do PNG (działa przez SSH)
import matplotlib.pyplot as plt

STATE_COLORS = {"DRIVING": "#bbf7d0", "SLOWING": "#fde68a", "STOP": "#fecaca",
                "RECZNY": "#bfdbfe"}


def num(s):
    return float(s) if s not in ("", None) else None


def load(path):
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def spans(rows):
    """Ciągłe odcinki czasu o tym samym stanie (rozbrojony = 'ROZBR', tryb ręczny = 'RECZNY')."""
    out, start, cur = [], None, None
    for r in rows:
        if r.get("tryb") == "RECZNY":
            key = "RECZNY"
        else:
            key = r["stan"] if r["uzbrojony"] == "1" else "ROZBR"
        t = float(r["t_s"])
        if key != cur:
            if cur is not None:
                out.append((cur, start, t))
            cur, start = key, t
    if cur is not None:
        out.append((cur, start, float(rows[-1]["t_s"])))
    return out


def main():
    if len(sys.argv) > 1:
        path = sys.argv[1]
    else:
        runs = sorted(glob.glob(os.path.join("logs", "run_*.csv")))
        if not runs:
            sys.exit("Brak plików logs/run_*.csv")
        path = runs[-1]
    rows = load(path)
    if len(rows) < 2:
        sys.exit(f"Za mało danych w {path}")

    t = [float(r["t_s"]) for r in rows]
    d_cam = [num(r["d_kam"]) for r in rows]
    d_son = [num(r["d_sonar"]) for r in rows]
    d_flt = [num(r["d_filtr"]) for r in rows]
    cmd = [num(r["cmd"]) or 0.0 for r in rows]
    tgt = [num(r["cel"]) or 0.0 for r in rows]
    fps = [num(r["fps"]) for r in rows]
    d_stop = num(rows[-1]["d_stop"])
    d_slow = num(rows[-1]["d_slow"])

    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(12, 7), sharex=True,
                                   gridspec_kw={"height_ratios": [2, 1]})
    for state, a, b in spans(rows):
        color = STATE_COLORS.get(state, "#e5e7eb")
        for ax in (ax1, ax2):
            ax.axvspan(a, b, color=color, alpha=0.6, lw=0)

    ax1.plot(t, d_son, ".", ms=3, color="#2563eb", label="sonar")
    ax1.plot(t, d_cam, ".", ms=4, color="#9333ea", label="kamera")
    ax1.plot(t, d_flt, "-", lw=1.4, color="#111827", label="dystans po filtrze")
    if d_stop:
        ax1.axhline(d_stop, color="#dc2626", ls="--", lw=1, label=f"próg STOP {d_stop:.2f} m")
    if d_slow:
        ax1.axhline(d_slow, color="#d97706", ls="--", lw=1, label=f"próg SLOWING {d_slow:.2f} m")
    ax1.set_ylabel("odległość [m]")
    ax1.set_ylim(0, 3)
    ax1.legend(loc="upper right", fontsize=8)
    ax1.set_title(os.path.basename(path) +
                  "   (tło: zielony DRIVING, żółty SLOWING, czerwony STOP, niebieski RĘCZNY, szary rozbrojony)",
                  fontsize=10)

    ax2.plot(t, tgt, "--", lw=1, color="#6b7280", label="prędkość docelowa")
    ax2.plot(t, cmd, "-", lw=1.6, color="#059669", label="prędkość wysłana (po rampie)")
    if "lewy" in rows[0]:                                 # nowsze logi: osobno każde koło
        lw_ = [num(r["lewy"]) or 0.0 for r in rows]
        pw_ = [num(r["prawy"]) or 0.0 for r in rows]
        if any(a != b for a, b in zip(lw_, pw_)):         # rysuj tylko, gdy były skręty
            ax2.plot(t, lw_, "-", lw=0.9, color="#2563eb", label="lewe koło")
            ax2.plot(t, pw_, "-", lw=0.9, color="#db2777", label="prawe koło")
    ax2.set_ylabel("prędkość [-1..1]")
    ax2.set_xlabel("czas od startu [s]")
    ax2.set_ylim(-1.05, 1.1)
    ax2.legend(loc="upper right", fontsize=8)

    fig.tight_layout()
    out = path[:-4] + ".png"
    fig.savefig(out, dpi=120)

    # Krótkie podsumowanie w konsoli
    stops = sum(1 for s, _, _ in spans(rows) if s == "STOP")
    valid = [x for x in d_flt if x is not None]
    fps_ok = [x for x in fps if x]
    print(f"Plik:            {path}")
    print(f"Czas nagrania:   {t[-1]:.1f} s, {len(rows)} klatek")
    print(f"Zdarzenia STOP:  {stops}")
    if valid:
        print(f"Najbliżej:       {min(valid):.2f} m")
    if fps_ok:
        print(f"Średnie FPS:     {sum(fps_ok) / len(fps_ok):.1f}")
    print(f"Wykres:          {out}")


if __name__ == "__main__":
    main()
