from fastapi import APIRouter

from app.api.v1 import analytics, auth, chat, parent, planner, quizzes, recovery, sessions, student

api_router = APIRouter(prefix="/api/v1")
api_router.include_router(auth.router)
api_router.include_router(student.router)
api_router.include_router(planner.router)
api_router.include_router(chat.router)
api_router.include_router(sessions.router)
api_router.include_router(quizzes.router)
api_router.include_router(recovery.router)
api_router.include_router(analytics.router)
api_router.include_router(parent.router)
