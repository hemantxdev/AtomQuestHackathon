# AtomQuest Goal Setting & Tracking Portal

A complete web-based portal built to satisfy the AtomQuest Hackathon problem statement.

## Features implemented
- Employee goal creation, validation, and submission
- Manager approval workflow with inline edit, approve, and return mechanisms
- Goal locking after approval and admin unlock capability
- Quarterly check-in capture for approved goals
- Progress scoring for Numeric, %, Timeline, and Zero-based UoM types
- Admin audit trail and CSV report export
- Shared goal creation for multiple employees with locked title/target and editable weight
- Manager shared KPI flow for team-level goals with primary-owner synced achievement updates
- Admin cycle management with active period override
- Admin org hierarchy management for managers and departments
- Completion dashboard and goal distribution analytics for audit-ready reporting

## Getting started

1. Install dependencies:

```powershell
python -m pip install -r requirements.txt
```

2. Run the app:

```powershell
python app.py
```

3. Open the portal in your browser:

```text
http://localhost:5000
```

## Sample accounts
- Admin: `admin` / `admin123`
- Manager: `manager1` / `manager123`
- Employee: `employee1` / `employee123`
- Employee: `employee2` / `employee123`

## Notes
- The SQLite database file `portal.db` is created automatically on first run.
- The system enforces goal weightage rules and maximum goal counts.
- The current quarter is derived from the system date and enables achievements during the configured windows.
- Admin can export a CSV report from the admin panel.

## File structure
- `app.py` &mdash; Flask web application and business logic
- `templates/` &mdash; Jinja2 pages for UI flows
- `static/style.css` &mdash; Portal styling
- `portal.db` &mdash; Auto-generated local database

## Next improvements
- Add Microsoft Entra ID / Azure AD integration
- Add email / Teams notification placeholders
- Add analytics dashboards and escalation rules
