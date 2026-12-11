from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import require_student
from app.models.user import User
from app.schemas.analytics import PerformanceAnalyticsOut, StreakAndAchievementsOut
from app.services.analytics_service import (
    get_student_performance,
    get_student_streaks_and_achievements,
)

router = APIRouter(prefix="/analytics", tags=["analytics"])


@router.get("/performance", response_model=PerformanceAnalyticsOut)
def get_performance(
    period: str = Query(default="daily", pattern="^(daily|weekly|monthly)$"),
    student: User = Depends(require_student),
    db: Session = Depends(get_db),
):
    """Return real daily, weekly, or monthly performance metrics for the student."""
    return get_student_performance(db=db, student_id=student.id, period=period)


@router.get("/streaks", response_model=StreakAndAchievementsOut)
def get_streaks(
    student: User = Depends(require_student),
    db: Session = Depends(get_db),
):
    """Return study streak, daily/weekly goal progress, and real session achievements."""
    return get_student_streaks_and_achievements(db=db, student_id=student.id)
