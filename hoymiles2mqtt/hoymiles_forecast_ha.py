#!/usr/bin/env python3
"""
Prognoza produkcji PV dla dodatku hoymiles2mqtt -- port `hoymiles_forecast.py`.

Ta sama metoda co w oryginale: nie modelujemy instalacji (nachylenie, azymut,
zacienienie są nieznane), tylko dopasowujemy "waty na W/m²" do tego, co dach
naprawdę zrobił w ostatnich dniach przy nasłonecznieniu, które Open-Meteo podaje
także wstecz. Współczynnik odświeża się sam, więc dryf sezonowy i brud na
panelach wchodzą do prognozy bez żadnej ręcznej korekty.

Różnica względem oryginału: zamiast `hoymiles.db` historia godzinowa produkcji
i zużycia jest trzymana w małym pliku JSON, dopisywanym z każdej próbki przez
hoymiles2mqtt. Pierwsze wypełnienie może pochodzić z `history_seed.json`
(eksport z bazy na Macu), potem plik żyje własnym życiem.
"""

import datetime as dt
import json
import logging
import os
import threading
import time
import urllib.parse
import urllib.request

log = logging.getLogger("hoymiles2mqtt.forecast")

API = "https://api.open-meteo.com/v1/forecast"
CACHE_TTL = 1800          # Open-Meteo odświeża prognozę co godzinę; częściej nie ma sensu
CALIBRATION_DAYS = 7      # ile dni wstecz brać do dopasowania
HISTORY_KEEP_DAYS = 35    # ile trzymać w pliku (kalibracja + margines)
MIN_FIT_HOURS = 4         # poniżej tego współczynnik to szum
MIN_SAMPLES_PER_HOUR = 10 # godzina z kilku próbek to zwykle brzeg sesji -- pomijamy
PV_TO_AC_EFF = 0.95       # jak w hoymiles_logger: sprawność DC->AC tego falownika


class ForecastError(Exception):
    pass


def _hour_key(ts):
    """Lokalna godzina jako 'YYYY-MM-DDTHH:00' -- tak samo kluczuje Open-Meteo (timezone=auto)."""
    return time.strftime("%Y-%m-%dT%H:00", time.localtime(ts))


# --------------------------------------------------------------------------- #
# historia godzinowa
# --------------------------------------------------------------------------- #

class HourlyHistory:
    """Średnie godzinowe PV [W] i zużycia [W], liczone przyrostowo z próbek."""

    def __init__(self, path, seed_path=None):
        self.path = path
        self.hours = {}  # key -> {"pv": suma W, "load": suma W, "n": liczba próbek}
        self._lock = threading.Lock()
        self._dirty = False
        self._load(seed_path)

    def _load(self, seed_path):
        src = None
        for candidate in (self.path, seed_path):
            if candidate and os.path.exists(candidate):
                src = candidate
                break
        if not src:
            log.info("brak historii godzinowej -- prognoza zacznie działać po pierwszym słonecznym dniu")
            return
        try:
            with open(src) as fh:
                raw = json.load(fh)
        except (OSError, ValueError) as exc:
            log.warning("nie mogę wczytać historii z %s: %s", src, exc)
            return
        for key, val in raw.items():
            n = int(val.get("n", 0))
            if n <= 0:
                continue
            # seed z Maca ma średnie ("pv_w"/"load_w"); własny plik ma sumy ("pv"/"load")
            if "pv" in val:
                self.hours[key] = {"pv": float(val["pv"]), "load": float(val.get("load", 0.0)), "n": n}
            else:
                self.hours[key] = {"pv": float(val.get("pv_w", 0.0)) * n,
                                   "load": float(val.get("load_w", 0.0)) * n, "n": n}
        log.info("historia godzinowa: %d godzin z %s", len(self.hours), src)
        if src != self.path:
            self._dirty = True
            self.save()

    def add(self, ts, pv_w, load_w):
        key = _hour_key(ts)
        with self._lock:
            h = self.hours.setdefault(key, {"pv": 0.0, "load": 0.0, "n": 0})
            h["pv"] += float(pv_w or 0)
            h["load"] += float(load_w or 0)
            h["n"] += 1
            self._dirty = True

    def prune(self):
        cutoff = _hour_key(time.time() - HISTORY_KEEP_DAYS * 86400)
        with self._lock:
            for key in [k for k in self.hours if k < cutoff]:
                del self.hours[key]
                self._dirty = True

    def save(self):
        with self._lock:
            if not self._dirty:
                return
            snapshot = dict(sorted(self.hours.items()))
            self._dirty = False
        try:
            os.makedirs(os.path.dirname(os.path.abspath(self.path)), exist_ok=True)
            tmp = self.path + ".tmp"
            with open(tmp, "w") as fh:
                json.dump(snapshot, fh)
            os.replace(tmp, self.path)
        except OSError as exc:
            log.warning("nie mogę zapisać historii do %s: %s", self.path, exc)

    def production(self, days=CALIBRATION_DAYS):
        """{godzina: średnia moc PV W} dla godzin z sensowną liczbą próbek."""
        cutoff = _hour_key(time.time() - days * 86400)
        with self._lock:
            return {k: v["pv"] / v["n"] for k, v in self.hours.items()
                    if k >= cutoff and v["n"] >= MIN_SAMPLES_PER_HOUR}

    def load_by_hour(self, days=CALIBRATION_DAYS):
        """Typowe zużycie domu dla każdej godziny doby (0-23), średnia z `days` dni."""
        cutoff = _hour_key(time.time() - days * 86400)
        acc = {}
        with self._lock:
            for k, v in self.hours.items():
                if k < cutoff or v["n"] < MIN_SAMPLES_PER_HOUR:
                    continue
                hour = int(k[11:13])
                a = acc.setdefault(hour, [0.0, 0])
                a[0] += v["load"] / v["n"]
                a[1] += 1
        return {h: s / n for h, (s, n) in acc.items() if n}


# --------------------------------------------------------------------------- #
# Open-Meteo i kalibracja (logika 1:1 z hoymiles_forecast.py)
# --------------------------------------------------------------------------- #

def fetch_irradiance(lat, lon, cache_path, past_days=CALIBRATION_DAYS, forecast_days=2, ttl=CACHE_TTL):
    key = f"{lat:.3f},{lon:.3f},{past_days},{forecast_days}"
    try:
        with open(cache_path) as fh:
            blob = json.load(fh)
        if blob.get("key") == key and time.time() - blob["fetched"] < ttl:
            return blob["hourly"]
    except (OSError, ValueError, KeyError):
        pass

    query = urllib.parse.urlencode({
        "latitude": lat, "longitude": lon,
        "hourly": "shortwave_radiation",
        "past_days": past_days, "forecast_days": forecast_days,
        "timezone": "auto",
    })
    try:
        with urllib.request.urlopen(f"{API}?{query}", timeout=20) as resp:
            data = json.load(resp)
    except Exception as exc:  # noqa: BLE001 -- sieć; każdy błąd znaczy to samo
        raise ForecastError(f"Open-Meteo niedostępne: {exc}") from exc
    try:
        hourly = dict(zip(data["hourly"]["time"], data["hourly"]["shortwave_radiation"]))
    except (KeyError, TypeError) as exc:
        raise ForecastError(f"nieoczekiwana odpowiedź Open-Meteo: {exc}") from exc
    try:
        os.makedirs(os.path.dirname(os.path.abspath(cache_path)), exist_ok=True)
        with open(cache_path, "w") as fh:
            json.dump({"key": key, "fetched": time.time(), "hourly": hourly}, fh)
    except OSError:
        pass
    return hourly


def calibrate(production, irradiance):
    """Najmniejsze kwadraty przez zero: W produkcji na W/m². (k, n_godzin, R²) albo None."""
    pairs = [(irradiance[h], p) for h, p in production.items()
             if h in irradiance and irradiance[h] is not None and irradiance[h] > 20]
    if len(pairs) < MIN_FIT_HOURS:
        return None
    sxy = sum(x * y for x, y in pairs)
    sxx = sum(x * x for x, _ in pairs)
    if sxx <= 0:
        return None
    k = sxy / sxx
    mean_y = sum(y for _, y in pairs) / len(pairs)
    ss_res = sum((y - k * x) ** 2 for x, y in pairs)
    ss_tot = sum((y - mean_y) ** 2 for _, y in pairs)
    r2 = 1 - ss_res / ss_tot if ss_tot > 0 else 0.0
    return k, len(pairs), r2


def build_forecast(history, lat, lon, cache_path, now=None):
    """Prognoza na dziś i jutro + słownik wh_hours dla Energy Dashboard."""
    now = now or time.time()
    irradiance = fetch_irradiance(lat, lon, cache_path)
    fit = calibrate(history.production(), irradiance)
    if not fit:
        raise ForecastError("za mało danych o produkcji, by skalibrować prognozę")
    k, n_hours, r2 = fit
    loads = history.load_by_hour()

    local_now = dt.datetime.fromtimestamp(now).astimezone()
    tz = local_now.tzinfo
    today = local_now.date()
    days = {}
    wh_hours = {}
    for offset, name in ((0, "today"), (1, "tomorrow")):
        day = today + dt.timedelta(days=offset)
        hours = []
        for hour in range(24):
            stamp = f"{day.isoformat()}T{hour:02d}:00"
            ghi = irradiance.get(stamp)
            if ghi is None:
                continue
            pv = max(k * ghi, 0.0)
            surplus = max(pv * PV_TO_AC_EFF - loads.get(hour, 0.0), 0.0)
            hours.append({"hour": hour, "ghi": ghi, "pv_w": round(pv), "surplus_w": round(surplus)})
            # Panel Energia rysuje punkt prognozy jako ŚRODEK okna (dymek "14:30-15:30"),
            # więc godzinę 15:00-16:00 trzeba podpisać 15:30, inaczej linia jest
            # przesunięta o pół godziny względem słupków produkcji.
            mid = dt.datetime(day.year, day.month, day.day, hour, 30, tzinfo=tz)
            wh_hours[mid.isoformat()] = round(pv)  # średnia moc W przez godzinę == Wh
        if not hours:
            continue
        days[name] = {
            "day": day.isoformat(),
            "hours": hours,
            "pv_kwh": round(sum(h["pv_w"] for h in hours) / 1000, 2),
            "surplus_kwh": round(sum(h["surplus_w"] for h in hours) / 1000, 2),
        }
    if "today" not in days:
        raise ForecastError(f"brak prognozy nasłonecznienia na {today}")

    # co jeszcze zostało z dzisiaj: pełne godziny po bieżącej + reszta bieżącej
    frac_left = 1 - (local_now.minute * 60 + local_now.second) / 3600
    remaining_wh = 0.0
    for h in days["today"]["hours"]:
        if h["hour"] > local_now.hour:
            remaining_wh += h["pv_w"]
        elif h["hour"] == local_now.hour:
            remaining_wh += h["pv_w"] * frac_left
    # najlepsze okno na ładowanie auta: godziny z nadwyżką >= 50% szczytu dnia
    peak = max((h["surplus_w"] for h in days["today"]["hours"]), default=0)
    window = [h["hour"] for h in days["today"]["hours"] if peak and h["surplus_w"] >= peak * 0.5]

    return {
        "generated_at": local_now.isoformat(timespec="seconds"),
        "location": {"lat": lat, "lon": lon},
        "calibration": {"watts_per_unit": round(k, 2), "fit_hours": n_hours, "fit_r2": round(r2, 3)},
        "today": days["today"],
        "tomorrow": days.get("tomorrow"),
        "remaining_today_kwh": round(remaining_wh / 1000, 2),
        "surplus_window_today": (f"{window[0]:02d}:00-{window[-1] + 1:02d}:00" if window else None),
        "wh_hours": wh_hours,
    }


# --------------------------------------------------------------------------- #
# wątek odświeżający
# --------------------------------------------------------------------------- #

class ForecastWorker(threading.Thread):
    """Co `interval` s liczy prognozę i oddaje ją przez callback; nie blokuje pętli Modbus."""

    def __init__(self, history, lat, lon, cache_path, on_update, interval=CACHE_TTL, stop_event=None):
        super().__init__(name="forecast", daemon=True)
        self.history, self.lat, self.lon, self.cache_path = history, lat, lon, cache_path
        self.on_update, self.interval = on_update, interval
        self.stop_event = stop_event or threading.Event()
        self.last = None
        self.last_error = None

    def run(self):
        # pierwsza próba dopiero po chwili -- niech historia zdąży się wczytać, a broker połączyć
        self.stop_event.wait(15)
        while not self.stop_event.is_set():
            try:
                self.history.prune()
                self.history.save()
                fc = build_forecast(self.history, self.lat, self.lon, self.cache_path)
                self.last, self.last_error = fc, None
                log.info("prognoza: dziś %.1f kWh (zostało %.1f), jutro %s kWh, "
                         "kalibracja %.1f W na W/m² z %d godz., R²=%.2f",
                         fc["today"]["pv_kwh"], fc["remaining_today_kwh"],
                         fc["tomorrow"]["pv_kwh"] if fc["tomorrow"] else "?",
                         fc["calibration"]["watts_per_unit"], fc["calibration"]["fit_hours"],
                         fc["calibration"]["fit_r2"])
                self.on_update(fc)
                wait = self.interval
            except ForecastError as exc:
                self.last_error = str(exc)
                log.warning("prognoza: %s -- kolejna próba za 10 min", exc)
                wait = 600
            except Exception as exc:  # noqa: BLE001
                self.last_error = str(exc)
                log.exception("prognoza: nieoczekiwany błąd: %s", exc)
                wait = 600
            self.stop_event.wait(wait)
