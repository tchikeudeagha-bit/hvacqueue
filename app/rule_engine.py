from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta


@dataclass
class NextActionDecision:
    action_type: str
    due_date: date
    notes: str


def decide_next_action(*, stage: str, touch_type: str, outcome: str | None) -> NextActionDecision:
    """Return the next action to keep momentum after every touch."""
    normalized_stage = (stage or "lead").strip().lower()
    normalized_touch = (touch_type or "call").strip().lower()
    normalized_outcome = (outcome or "").strip().lower()

    if normalized_touch == "import":
        return NextActionDecision(
            action_type="first_touch",
            due_date=date.today(),
            notes="Initial outreach created from import",
        )

    # Basic V1 policy: tighter loops for hot accounts, slower loops for cold ones.
    if normalized_outcome in {"closed_won", "won"}:
        return NextActionDecision(
            action_type="onboard",
            due_date=date.today() + timedelta(days=1),
            notes="Kick off onboarding",
        )

    if normalized_outcome in {"closed_lost", "lost", "do_not_contact"}:
        return NextActionDecision(
            action_type="archive_check",
            due_date=date.today() + timedelta(days=90),
            notes="Long-term recycle check",
        )

    if normalized_stage in {"negotiation", "proposal"}:
        return NextActionDecision(
            action_type="follow_up",
            due_date=date.today() + timedelta(days=2),
            notes=f"Follow up after {normalized_touch}",
        )

    if normalized_stage in {"qualified"}:
        return NextActionDecision(
            action_type="follow_up",
            due_date=date.today() + timedelta(days=4),
            notes=f"Advance qualified account after {normalized_touch}",
        )

    return NextActionDecision(
        action_type="follow_up",
        due_date=date.today() + timedelta(days=7),
        notes=f"Keep lead warm after {normalized_touch}",
    )
