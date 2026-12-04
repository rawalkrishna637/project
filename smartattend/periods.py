"""Fixed 50-minute college periods, with morning break and lunch."""

PERIODS = [
    {"start": "08:00", "end": "08:50", "label": "Period 1"},
    {"start": "08:50", "end": "09:40", "label": "Period 2"},
    {"start": "10:00", "end": "10:50", "label": "Period 3"},
    {"start": "10:50", "end": "11:40", "label": "Period 4"},
    {"start": "11:40", "end": "12:30", "label": "Period 5"},
    {"start": "13:50", "end": "14:40", "label": "Period 6"},
    {"start": "14:40", "end": "15:30", "label": "Period 7"},
    {"start": "15:30", "end": "16:20", "label": "Period 8"},
]

BREAKS = [
    {"start": "09:40", "end": "10:00", "label": "Break"},
    {"start": "12:30", "end": "13:00", "label": "Break"},
    {"start": "13:00", "end": "13:50", "label": "Lunch"},
]

PERIOD_ENDS = {period["start"]: period["end"] for period in PERIODS}
PERIOD_LABELS = {
    period["start"]: f"Period {index}" for index, period in enumerate(PERIODS, 1)
}
PERIOD_NUMBERS = {
    period["start"]: index for index, period in enumerate(PERIODS, 1)
}


def period_label(start):
    key = start.strftime("%H:%M") if hasattr(start, "strftime") else start
    return PERIOD_LABELS.get(key, "")
