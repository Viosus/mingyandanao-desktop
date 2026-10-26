"""后台任务的查看、推送、停止（2026-10-26 网页版第 0 期）。只有提交它的人看得见、停得了。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse

from web.server import sse
from web.server.deps import WebUser, current_user
from web.server.jobs import stream

router = APIRouter()

NO_SUCH_JOB = "没有这个任务。"


def _job(request: Request, job_id: str, user: WebUser):
    job = request.app.state.brain.jobs.get(job_id, user.key)
    if job is None:
        raise HTTPException(status_code=404, detail=NO_SUCH_JOB)
    return job


@router.get("/jobs/{job_id}")
def job_status(job_id: str, request: Request, user: WebUser = Depends(current_user)) -> dict:
    return _job(request, job_id, user).snapshot()


@router.get("/jobs/{job_id}/events")
def job_events(job_id: str, request: Request, after: int = 0, user: WebUser = Depends(current_user)):
    job = _job(request, job_id, user)
    last = request.headers.get("last-event-id") or ""
    start = int(last) if last.isdigit() else max(0, after)
    beat = float(request.app.state.brain.settings["jobs"]["heartbeat_s"])
    return StreamingResponse(stream(job, after=start, heartbeat_s=beat), media_type=sse.MEDIA_TYPE,
                             headers=sse.HEADERS)


@router.post("/jobs/{job_id}/stop")
def job_stop(job_id: str, request: Request, user: WebUser = Depends(current_user)) -> dict:
    _job(request, job_id, user)
    request.app.state.brain.jobs.stop(job_id, user.key)
    return {"ok": True}
