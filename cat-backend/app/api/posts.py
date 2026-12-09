import json
from typing import List

from fastapi import APIRouter, Depends, Form, HTTPException, Query, UploadFile, File, Request
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.database import get_db
from app import crud, schemas, models
from app.api.auth import ROLE_ADMIN, require_auth, require_reviewer_or_admin
from app.api.upload import save_upload
from app.models import User
from app.ratelimit import limit
from app.config import settings

router = APIRouter(prefix="/api/posts", tags=["posts"])


class HandleAction(BaseModel):
    action: str = "dismiss"


async def _save_images(files: List[UploadFile]) -> List[str]:
    paths = []
    for file in files:
        paths.append(await save_upload(file, "posts"))
    return paths


@router.get("", response_model=schemas.PaginatedPostsResponse)
def list_posts(
    topic: str = "all",
    keyword: str = None,
    skip: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=200),
    db: Session = Depends(get_db),
    user: User = Depends(require_auth),
):
    if topic not in {"all", "find", "daily", "health", "suggest"}:
        raise HTTPException(status_code=400, detail="Invalid topic")
    total = crud.count_posts(db, topic=topic, keyword=keyword)
    if keyword and keyword.strip():
        items = crud.search_posts(db, keyword=keyword.strip(), skip=skip, limit=limit, current_user_id=user.id)
    else:
        items = crud.get_posts(db, topic=topic, skip=skip, limit=limit, current_user_id=user.id)
    has_more = (skip + limit) < total
    return schemas.PaginatedPostsResponse(items=items, total=total, has_more=has_more)


@router.post("", response_model=schemas.PostResponse)
@limit(f"{settings.RATE_POST_PER_MIN}/minute")
async def create_post(
    request: Request,
    topic: str = Form("daily"),
    content: str = Form(...),
    tags: str = Form("[]"),
    relatedCatId: str = Form(None),
    postType: str = Form("discussion"),
    pollOptions: str = Form("[]"),
    files: List[UploadFile] = File(default=[]),
    db: Session = Depends(get_db),
    user: User = Depends(require_auth),
):
    if not content.strip():
        raise HTTPException(status_code=400, detail="Content cannot be empty")
    if len(content) > 500:
        raise HTTPException(status_code=400, detail="Content is too long")

    try:
        tag_list = json.loads(tags) if tags else []
    except (json.JSONDecodeError, TypeError):
        raise HTTPException(status_code=400, detail="Invalid tags format: must be valid JSON array")
    rel_id = int(relatedCatId) if relatedCatId and relatedCatId != "null" else None
    try:
        poll_option_list = json.loads(pollOptions) if pollOptions else []
    except (json.JSONDecodeError, TypeError):
        raise HTTPException(status_code=400, detail="Invalid poll options format: must be valid JSON array")

    image_paths = await _save_images(files) if files else []

    post_data = schemas.PostCreate(
        topic=topic,
        content=content.strip(),
        tags=tag_list,
        relatedCatId=rel_id,
        postType=postType,
        pollOptions=poll_option_list,
    )
    try:
        return crud.create_post(db, post_data, user.id, image_paths)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/reports", response_model=List[schemas.ReportResponse])
def list_reports(
    status: str = "pending",
    skip: int = 0,
    limit: int = 50,
    db: Session = Depends(get_db),
    user: User = Depends(require_reviewer_or_admin),
):
    return crud.get_reports(db, status=status, skip=skip, limit=limit)


@router.get("/{post_id}", response_model=schemas.PostResponse)
def get_post(
    post_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_auth),
):
    post = crud.get_post(db, post_id)
    if not post:
        raise HTTPException(status_code=404, detail="Post not found")
    return crud._serialize_post(post, user.id)


@router.put("/{post_id}", response_model=schemas.PostResponse)
def update_post(
    post_id: int,
    post_update: schemas.PostUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(require_auth),
):
    result = crud.update_post(db, post_id, post_update, user.id)
    if not result:
        raise HTTPException(status_code=403, detail="Not authorized or post not found")
    return result


@router.delete("/{post_id}")
def delete_post(
    post_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_auth),
):
    is_admin = user.role == ROLE_ADMIN
    ok = crud.delete_post(db, post_id, user.id, is_admin)
    if not ok:
        raise HTTPException(status_code=403, detail="Not authorized or post not found")
    return {"ok": True}


@router.post("/{post_id}/like", response_model=schemas.PostResponse)
def like_post(
    post_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_auth),
):
    post = crud.toggle_post_like(db, post_id, user.id)
    if not post:
        raise HTTPException(status_code=404, detail="Post not found")
    db_post = db.query(models.Post).filter(models.Post.id == post_id).first()
    if db_post and db_post.user_id != user.id:
        like_record = db.query(models.PostLike).filter(
            models.PostLike.post_id == post_id,
            models.PostLike.user_id == user.id,
        ).first()
        if like_record:
            crud.create_notification(
                db, user_id=db_post.user_id, notification_type="post_like",
                title="有人赞了你的帖子", content=f"{user.nickname} 赞了你的帖子",
                related_id=post_id, related_type="post",
            )
    return post


@router.get("/{post_id}/comments", response_model=List[schemas.CommentResponse])
def list_comments(
    post_id: int,
    skip: int = 0,
    limit: int = 50,
    db: Session = Depends(get_db),
    user: User = Depends(require_auth),
):
    return crud.get_comments(db, post_id=post_id, skip=skip, limit=limit)


@router.post("/{post_id}/comments", response_model=schemas.CommentResponse)
def create_comment(
    post_id: int,
    comment: schemas.CommentCreate,
    db: Session = Depends(get_db),
    user: User = Depends(require_auth),
):
    if not comment.content.strip():
        raise HTTPException(status_code=400, detail="Comment cannot be empty")
    if len(comment.content) > 300:
        raise HTTPException(status_code=400, detail="Comment is too long")
    created = crud.create_comment(db, post_id=post_id, comment=comment, user_id=user.id)
    if not created:
        raise HTTPException(status_code=404, detail="Post not found")
    return created


@router.post("/{post_id}/report")
def report_post(
    post_id: int,
    report: schemas.ReportCreate,
    db: Session = Depends(get_db),
    user: User = Depends(require_auth),
):
    ok = crud.report_post(db, post_id, user.id, report.reason)
    if not ok:
        raise HTTPException(status_code=400, detail="Already reported or post not found")
    return {"ok": True}


@router.post("/reports/{report_id}/handle")
def handle_report(
    report_id: int,
    body: HandleAction,
    db: Session = Depends(get_db),
    user: User = Depends(require_reviewer_or_admin),
):
    if body.action not in {"dismiss", "hide"}:
        raise HTTPException(status_code=400, detail="Action must be dismiss or hide")
    before = db.query(models.Report).filter(models.Report.id == report_id).first()
    before_json = schemas.ReportResponse(
        id=before.id,
        postId=before.post_id,
        post_title=before.post.content[:50] if before.post else "",
        reported_by=before.reported_by,
        reason=before.reason,
        status=before.status,
        created_at=before.created_at,
    ).model_dump_json() if before else None
    ok = crud.handle_report(db, report_id, body.action, user.id)
    if not ok:
        raise HTTPException(status_code=404, detail="Report not found")
    after = db.query(models.Report).filter(models.Report.id == report_id).first()
    after_json = schemas.ReportResponse(
        id=after.id,
        postId=after.post_id,
        post_title=after.post.content[:50] if after.post else "",
        reported_by=after.reported_by,
        reason=after.reason,
        status=after.status,
        created_at=after.created_at,
    ).model_dump_json() if after else None
    crud.create_audit_log(
        db,
        action=f"report_{body.action}",
        entity_type="report",
        entity_id=report_id,
        old_value=before_json,
        new_value=after_json,
        performed_by=user.nickname,
    )
    return {"ok": True}


class PollVoteRequest(BaseModel):
    option_index: int


@router.post("/{post_id}/poll-vote", response_model=schemas.PostResponse)
def poll_vote(
    post_id: int,
    body: PollVoteRequest,
    db: Session = Depends(get_db),
    user: User = Depends(require_auth),
):
    result = crud.poll_vote(db, post_id, user.id, body.option_index)
    if not result:
        raise HTTPException(status_code=400, detail="投票失败：帖子不存在、非投票帖或选项无效")
    return result


class AcceptAnswerRequest(BaseModel):
    comment_id: int


@router.post("/{post_id}/accept-answer", response_model=schemas.PostResponse)
def accept_answer(
    post_id: int,
    body: AcceptAnswerRequest,
    db: Session = Depends(get_db),
    user: User = Depends(require_auth),
):
    is_admin = user.role == ROLE_ADMIN
    result = crud.accept_answer(db, post_id, body.comment_id, user.id, is_admin)
    if not result:
        raise HTTPException(status_code=403, detail="无法采纳：权限不足或帖子/评论不存在")
    return result
