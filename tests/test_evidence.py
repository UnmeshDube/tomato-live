import pytest

from app.modules.evidence import Facts, classify


@pytest.mark.parametrize(
    ("fact", "reason"),
    [
        (Facts("PLACED", "PENDING", 120), "PAYMENT_PENDING"),
        (Facts("PLACED", "FAILED", 300), "UNKNOWN"),
        (Facts("PLACED", "SUCCEEDED", 400, paid_seconds=301), "RESTAURANT_DELAY"),
        (Facts("ACCEPTED", "SUCCEEDED", 1200), "RESTAURANT_DELAY"),
        (Facts("READY", "SUCCEEDED", 100), "UNKNOWN"),
        (Facts("READY", "SUCCEEDED", 90, empty_search_seconds=61), "UNKNOWN"),
        (Facts("READY", "SUCCEEDED", 90, empty_search_seconds=59), "NO_AVAILABLE_RIDER"),
        (Facts("READY", "SUCCEEDED", 90, unsuccessful=True), "RIDER_ACCEPTANCE_DELAY"),
        (Facts("READY", "SUCCEEDED", 700, assigned_seconds=600), "PICKUP_DELAY"),
        (Facts("PICKED_UP", "SUCCEEDED", 1800), "UNKNOWN"),
        (Facts("PICKED_UP", "SUCCEEDED", 601, pickup_eta=5), "DELIVERY_DELAY"),
        (Facts("PICKED_UP", "SUCCEEDED", 1800, offline=True), "RIDER_OFFLINE"),
        (Facts("CANCELLED", "SUCCEEDED", 1800, offline=True), "UNKNOWN"),
    ],
)
def test_classification(fact: Facts, reason: str) -> None:
    assert classify(fact) == reason
