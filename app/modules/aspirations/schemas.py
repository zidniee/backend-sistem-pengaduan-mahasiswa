from typing import List, Optional

from pydantic import BaseModel, ConfigDict, Field


class CategoryResponse(BaseModel):
    """Public metadata representation of an active aspiration category."""

    model_config = ConfigDict(from_attributes=True)

    id: int = Field(..., ge=1, description="ID stabil kategori dari tabel master kategori")
    nama: str = Field(..., description="Nama kanonik kategori aspirasi")
    deskripsi: Optional[str] = Field(
        default=None,
        description="Penjelasan cakupan kategori aspirasi",
    )
    target_sla_hari: int = Field(
        ...,
        ge=1,
        description="Target SLA penanganan default dalam satuan hari",
    )


class CategoryListResponse(BaseModel):
    """Direct domain payload for GET /api/v1/meta/categories."""

    categories: List[CategoryResponse] = Field(
        default_factory=list,
        description="Daftar kategori aspirasi aktif terurut berdasarkan ID",
    )
