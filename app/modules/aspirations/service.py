from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.aspirations.repository import CategoryRepository
from app.modules.aspirations.schemas import CategoryListResponse, CategoryResponse


class CategoryService:
    """Business service for public aspiration metadata queries."""

    @staticmethod
    async def list_active_categories(session: AsyncSession) -> CategoryListResponse:
        """Fetch active non-deleted categories from MySQL and map to response schema."""
        records = await CategoryRepository.list_active(session)
        return CategoryListResponse(
            categories=[CategoryResponse.model_validate(record) for record in records]
        )
