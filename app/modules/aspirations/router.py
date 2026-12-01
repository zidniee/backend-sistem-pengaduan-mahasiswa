from fastapi import APIRouter, status

from app.core.response import ApiErrorResponse
from app.models.dependencies import DatabaseSession
from app.modules.aspirations.schemas import CategoryListResponse
from app.modules.aspirations.service import CategoryService

meta_router = APIRouter(prefix="/meta", tags=["Metadata"])
router = APIRouter()


@meta_router.get(
    "/categories",
    response_model=CategoryListResponse,
    status_code=status.HTTP_200_OK,
    summary="Ambil daftar kategori aspirasi aktif",
    description=(
        "Mengambil seluruh master kategori aspirasi yang aktif (`is_active=True`) "
        "dan belum dihapus (`deleted_at IS NULL`) dari basis data MySQL secara terurut berdasarkan ID."
    ),
    responses={
        status.HTTP_429_TOO_MANY_REQUESTS: {
            "model": ApiErrorResponse,
            "description": "Batas permintaan global terlampaui.",
        },
        status.HTTP_500_INTERNAL_SERVER_ERROR: {
            "model": ApiErrorResponse,
            "description": "Kesalahan transaksi basis data atau server internal.",
        },
        status.HTTP_503_SERVICE_UNAVAILABLE: {
            "model": ApiErrorResponse,
            "description": "Layanan rate limiter sementara tidak tersedia (fail-closed).",
        },
    },
)
async def list_categories(db: DatabaseSession) -> CategoryListResponse:
    """Return all active, non-deleted aspiration categories from MySQL."""
    return await CategoryService.list_active_categories(db)


router.include_router(meta_router)
