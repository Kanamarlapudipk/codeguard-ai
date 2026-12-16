import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import get_current_user
from app.db.session import get_session
from app.models import Review, ReviewFinding

router = APIRouter(prefix="/findings", tags=["findings"])


@router.get("/{finding_id}")
async def finding_detail(
    finding_id: str,
    session: AsyncSession = Depends(get_session),  # noqa: B008
    user: dict[str, str] = Depends(get_current_user),  # noqa: B008
) -> dict[str, Any]:
    try:
        finding_uuid = uuid.UUID(finding_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="Finding not found") from exc

    finding = await session.get(ReviewFinding, finding_uuid)
    if finding is None:
        raise HTTPException(status_code=404, detail="Finding not found")
    review = await session.get(Review, finding.review_id)
    if review is None:
        raise HTTPException(status_code=404, detail="Finding not found")
    if str(review.author_id) != user["id"]:
        raise HTTPException(status_code=403, detail="Forbidden")

    return {
        "id": str(finding.id),
        "review_id": str(finding.review_id),
        "agent_name": finding.agent_name,
        "category": finding.category,
        "title": finding.title,
        "description": finding.description,
        "file_path": finding.file_path,
        "line_number": finding.line_number,
        "severity": finding.severity.value,
        "confidence": finding.confidence,
        "remediation": finding.remediation,
        "verified": finding.verified,
    }
