import uuid

from sqlalchemy import String
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.db.base import NAMING_CONVENTION, Base, TimestampMixin, UUIDPrimaryKeyMixin


class _Widget(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "_test_widgets"
    name: Mapped[str] = mapped_column(String(50))


def test_mixins_provide_uuid_pk_and_timestamps(sqlite_session_factory):
    session: Session = sqlite_session_factory()
    Base.metadata.create_all(session.get_bind(), tables=[_Widget.__table__])

    widget = _Widget(name="w")
    session.add(widget)
    session.commit()
    session.refresh(widget)

    assert isinstance(widget.id, uuid.UUID)
    assert widget.created_at is not None
    assert widget.updated_at is not None


def test_metadata_uses_naming_convention():
    assert Base.metadata.naming_convention == NAMING_CONVENTION
