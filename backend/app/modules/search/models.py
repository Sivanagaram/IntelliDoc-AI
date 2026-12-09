from __future__ import annotations

from decimal import Decimal
from uuid import UUID

from sqlalchemy import BigInteger, ForeignKey, Integer, Numeric, Text
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, CreatedAt, UUIDPk


class DocumentChunk(UUIDPk, CreatedAt, Base):
    __tablename__ = "document_chunks"
    org_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True))
    document_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("documents.id", ondelete="CASCADE"))
    page_number: Mapped[int] = mapped_column(Integer)
    chunk_index: Mapped[int] = mapped_column(Integer)
    text: Mapped[str] = mapped_column(Text)
    token_count: Mapped[int] = mapped_column(Integer)
    bbox: Mapped[list[Decimal] | None] = mapped_column(ARRAY(Numeric))
    faiss_id: Mapped[int] = mapped_column(BigInteger)
    embedding_model: Mapped[str] = mapped_column(Text)
    # text_tsv is a GENERATED column; it is queried through SQL only.
