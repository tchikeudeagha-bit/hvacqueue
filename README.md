# Queue Machine V1

A minimal operations queue: one account per business, every touch logged, next action auto-created.

## Run

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
uvicorn app.main:app --reload
```

Open:

- http://127.0.0.1:8000/today
- http://127.0.0.1:8000/import

## CSV format

Required columns:

- `name`

Optional columns:

- `owner_name`
- `phone`
- `email`
- `stage` (lead, qualified, proposal, negotiation, closed_won, closed_lost)
- `priority` (1-5, lower is hotter)
- `notes`
