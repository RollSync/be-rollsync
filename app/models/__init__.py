# Imports every model, so relationships and the metadata see all tables. Each
# new models/model_<area>.py is imported here.

from app.models.base import Base

__all__ = ["Base"]
