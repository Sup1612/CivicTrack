"""OWNER: M1. Import every M1 ORM module so Base.metadata is complete (Alembic env, tests, app start-up)."""
from app.core import models as core_models  # noqa: F401
from app.domains.channels import models as channel_models  # noqa: F401
from app.domains.registry import models as registry_models  # noqa: F401
from app.domains.ticketing import models as ticketing_models  # noqa: F401
