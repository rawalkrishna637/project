# SmartAttend

Flask attendance portal with face-recognition marking, a date-based timetable
calendar, subject schedules, reports and admin user management.

## Requirements

- Python 3.11+ (developed on 3.13)
- MySQL 8 (optional — SQLite works with zero setup)

## Quick start

```bash
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt

flask --app run.py seed            # optional demo data
python run.py                      # http://127.0.0.1:5050
```

The face models in `smartattend/models/` are committed, so the app starts
without extra downloads. Without a `.env` the app uses SQLite
(`instance/smartattend.db`).

Demo logins created by `seed`:

| Username     | Password    | Role                     |
|--------------|-------------|--------------------------|
| `admin`      | `admin123`  | Administrator            |
| `teacher1`   | `teacher123`| Teacher (manages student logins) |
| `1hk24cs001` | `student123`| Student (view-only)      |

Change these before any real use.

## MySQL (optional)

```bash
mysql -u root -p < database/init.sql
cp .env.example .env
# edit DATABASE_URL / SECRET_KEY in .env
```

Tables are created automatically on first start.

## Tests

```bash
pytest -q
```

## Project layout

```
run.py                    launcher (debug on port 5050)
smartattend/              Flask app package
  admin.py                students, classes, subjects, users, audit
  attendance.py           sessions, scanning, timetable calendar
  classroom.py            subject schedules
  reports.py              class reports and overview insights
  recognition.py          YuNet + SFace face pipeline
  periods.py              fixed 50-minute daily periods
  models/                 face model weights (committed)
  static/, templates/     UI (glass dark theme)
database/init.sql         MySQL bootstrap (optional)
tests/                    pytest suite
```

## Notes

- Port 5050 avoids macOS AirPlay on 5000.
- `.env` is intentionally not committed; copy `.env.example` and adjust.
