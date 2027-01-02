#!/usr/bin/env python3
"""
Check outbox metrics and evaluate alerts.
Used by GitHub Actions outbox-processor workflow.
"""

import os
import sys

sys.path.insert(0, ".")

from app.database import SessionLocal
from app.monitoring import get_outbox_metrics, evaluate_outbox_alerts, AlertSeverity


def main() -> int:
    metrics = get_outbox_metrics(SessionLocal)
    print("Outbox metrics:")
    for k, v in metrics.items():
        print(f"  {k}: {v}")

    alerts = evaluate_outbox_alerts(metrics)
    for a in alerts:
        print(f"ALERT [{a.severity.value.upper()}]: {a.title} - {a.message}")

    critical_high = [a for a in alerts if a.severity in (AlertSeverity.CRITICAL, AlertSeverity.HIGH)]
    return 1 if critical_high else 0


if __name__ == "__main__":
    sys.exit(main())