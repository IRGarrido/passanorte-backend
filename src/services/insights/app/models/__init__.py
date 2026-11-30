"""Modelos do serviço insights: imports registram as tabelas no metadata do Alembic."""
from services.insights.app.models.economy import CouponFact, EconomicFact, TouristDimension  # noqa: F401
from services.insights.app.models.facts import AccessLog, TouristLogin, VisitFact  # noqa: F401
