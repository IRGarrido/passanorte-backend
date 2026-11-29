"""Modelos do serviço gamification: imports registram as tabelas no metadata do Alembic."""
from services.gamification.app.models.audit import AuditLog  # noqa: F401
from services.gamification.app.models.enrollment import (  # noqa: F401
    CreditIntent,
    EnrollmentStatus,
    RouteCompletion,
    RouteEnrollment,
)
