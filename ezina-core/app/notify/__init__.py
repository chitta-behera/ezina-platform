"""Notifications from the `notification_events` outbox: the business rules record events; this package turns them
into emails (the only channel for now) and sends them with retries."""
