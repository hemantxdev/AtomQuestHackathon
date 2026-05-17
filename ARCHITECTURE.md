# AtomQuest Portal Architecture

This solution is a lightweight, contest-ready web application built with Flask and SQLite.

## Architecture Overview

- **Flask backend** handles authentication, role-based access, goal lifecycle management, check-in tracking, approvals, audit logging, and reporting.
- **SQLite database** stores users, goals, achievements, check-ins, audits, and application settings for fast local deployment.
- **Jinja2 templates** render a responsive portal UI for Employees, Managers, and Admins.
- **CSS styling** provides a polished portal interface without requiring bulky frontend frameworks.

## Component Flow

```mermaid
flowchart LR
    Browser -->|HTTP| FlaskApp[Flask Web App]
    FlaskApp --> DB[SQLite Database]
    FlaskApp -->|renders| Templates[Jinja2 Templates]
    DB -->|stores| Users[Users]
    DB -->|stores| Goals[Goals]
    DB -->|stores| Achievements[Achievements]
    DB -->|stores| Checkins[Check-ins]
    DB -->|stores| Audits[Audit Trail]
    DB -->|stores| Settings[App Settings]
```

## Key Features

- Role-based workflows for Employee, Manager, and Admin
- Goal weight validation and approval locking
- Quarterly check-in windows with progress scoring
- Shared goals with synchronized achievement updates
- Admin dashboard with active period control and real-time completion analytics
- Exportable CSV reports for compliance and governance
