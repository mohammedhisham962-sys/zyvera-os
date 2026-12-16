"""API v1 router aggregation."""

from fastapi import APIRouter

from app.api.v1 import (
    agents_ai,
    approvals,
    auth,
    monitoring,
    notifications,
    orchestration,
    organizations,
    projects,
    tickets,
    workspaces,
)

api_router = APIRouter(prefix="/api/v1")
api_router.include_router(auth.router)
api_router.include_router(organizations.router)
api_router.include_router(projects.router)
api_router.include_router(projects.directory_router)
api_router.include_router(tickets.router)
api_router.include_router(tickets.directory_router)
api_router.include_router(approvals.router)
api_router.include_router(approvals.directory_router)
api_router.include_router(notifications.router)
api_router.include_router(agents_ai.agents_router)
api_router.include_router(agents_ai.ai_router)
api_router.include_router(orchestration.router)
api_router.include_router(orchestration.directory_router)
api_router.include_router(workspaces.router)
api_router.include_router(monitoring.router)
