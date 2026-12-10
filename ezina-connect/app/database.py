"""Re-export of the shared database base (ezina_domain.database): one definition for ezina-connect and ezina-core."""
from ezina_domain.database import (  # noqa: F401
    JSONType,
    Base,
    Database,
    TimestampMixin,
    UUIDPk,
    advisory_xact_lock,
    aware,
    normalize_database_url,
    utcnow,
)
