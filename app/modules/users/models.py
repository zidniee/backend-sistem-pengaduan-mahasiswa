import enum
from datetime import datetime
from typing import List, Optional

from sqlalchemy import (
    Boolean,
    DateTime,
    Enum,
    ForeignKey,
    Integer,
    String,
    Text,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin

class userRole(str, enum.Enum):
    """User role in the system."""
    ADMIN = "ADMIN"
    USER = "USER"
    MODERATOR = "MODERATOR"

