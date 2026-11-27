#!/usr/bin/env python3
"""
Strefy i cena taryfy G13 (TAURON Dystrybucja / TAURON Sprzedaż).

Strefy wg taryfy:
  * szczyt przedpołudniowy   dni robocze 7:00-13:00, cały rok
  * szczyt popołudniowy      dni robocze 19:00-22:00 (1 IV - 30 IX)
                             dni robocze 16:00-21:00 (1 X - 31 III)
  * pozostałe godziny doby   reszta dni roboczych oraz całe soboty, niedziele
                             i święta ustawowe

Ceny podaje się jako sumę składników ZMIENNYCH netto za kWh z faktury
(energia czynna + składnik zmienny sieciowy + jakościowa + OZE + kogeneracyjna);
skrypt dolicza VAT. Opłaty stałe miesięczne (handlowa, mocowa, abonament,
przesyłowa stała) nie zależą od zużycia i nie wchodzą w cenę za kWh.
"""

import datetime as dt

ZONE_MORNING = "szczyt_przedpoludniowy"
ZONE_EVENING = "szczyt_popoludniowy"
ZONE_OFFPEAK = "pozaszczyt"

ZONE_LABELS = {
    ZONE_MORNING: "Szczyt przedpołudniowy",
    ZONE_EVENING: "Szczyt popołudniowy",
    ZONE_OFFPEAK: "Pozostałe godziny",
}

# Z faktury TAURON, cennik EE_GD GSC Int Eko_NowaEnergia (2026), zł/kWh netto:
#   energia czynna + skł. zmienny sieciowy + jakościowa 0.0332 + OZE 0.0073 + kogeneracyjna 0.0030
DEFAULT_PRICES_NET = {
    ZONE_MORNING: 0.46980 + 0.22030 + 0.03320 + 0.00730 + 0.00300,   # 0.73360
    ZONE_EVENING: 0.77970 + 0.38980 + 0.03320 + 0.00730 + 0.00300,   # 1.21300
    ZONE_OFFPEAK: 0.42420 + 0.03920 + 0.03320 + 0.00730 + 0.00300,   # 0.50690
}
DEFAULT_VAT_PCT = 23.0


def easter_sunday(year):
    """Wielkanoc (algorytm Meeusa/Jonesa/Butchera, kalendarz gregoriański)."""
    a = year % 19
    b, c = divmod(year, 100)
    d, e = divmod(b, 4)
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    month, day = divmod(h + l - 7 * m + 114, 31)
    return dt.date(year, month, day + 1)


def polish_holidays(year):
    """Dni ustawowo wolne od pracy w Polsce."""
    easter = easter_sunday(year)
    fixed = [(1, 1), (1, 6), (5, 1), (5, 3), (8, 15), (11, 1), (11, 11), (12, 24), (12, 25), (12, 26)]
    days = {dt.date(year, m, d) for m, d in fixed}
    days |= {easter, easter + dt.timedelta(days=1),            # Wielkanoc, Poniedziałek Wielkanocny
             easter + dt.timedelta(days=49),                   # Zielone Świątki
             easter + dt.timedelta(days=60)}                   # Boże Ciało
    if year < 2025:
        days.discard(dt.date(year, 12, 24))                   # Wigilia wolna dopiero od 2025
    return days


def is_working_day(day):
    return day.weekday() < 5 and day not in polish_holidays(day.year)


def zone_at(when):
    """Strefa G13 dla lokalnego `datetime`."""
    if not is_working_day(when.date()):
        return ZONE_OFFPEAK
    h = when.hour
    if 7 <= h < 13:
        return ZONE_MORNING
    summer = 4 <= when.month <= 9
    if (summer and 19 <= h < 22) or (not summer and 16 <= h < 21):
        return ZONE_EVENING
    return ZONE_OFFPEAK


def next_zone_change(when):
    """Najbliższy moment zmiany strefy (do sensora 'do kiedy ta cena')."""
    zone = zone_at(when)
    probe = when.replace(minute=0, second=0, microsecond=0)
    for _ in range(24 * 8):
        probe += dt.timedelta(hours=1)
        if zone_at(probe) != zone:
            return probe
    return None


class TariffG13:
    def __init__(self, prices_net=None, vat_pct=DEFAULT_VAT_PCT):
        self.prices_net = dict(DEFAULT_PRICES_NET)
        if prices_net:
            self.prices_net.update({k: float(v) for k, v in prices_net.items() if v is not None})
        self.vat = 1 + float(vat_pct) / 100

    def gross(self, zone):
        return round(self.prices_net[zone] * self.vat, 4)

    def state(self, when=None):
        when = when or dt.datetime.now().astimezone()
        zone = zone_at(when)
        change = next_zone_change(when)
        return {
            "tariff_zone": zone,
            "tariff_zone_label": ZONE_LABELS[zone],
            "import_price": self.gross(zone),
            "import_price_net": round(self.prices_net[zone], 4),
            "tariff_zone_until": change.isoformat(timespec="minutes") if change else None,
            "price_morning_peak": self.gross(ZONE_MORNING),
            "price_evening_peak": self.gross(ZONE_EVENING),
            "price_offpeak": self.gross(ZONE_OFFPEAK),
        }
