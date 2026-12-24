"""进度看板：完成百分比 + 连续打卡天数 + 一周圆点（第 5 步）。

连续打卡的口径（前端展示要跟这里一致）：
- 今天已打卡 → 从今天往前数。
- 今天还没打卡 → 从昨天往前数（不把「今天还没开始学」算成断签）。
- 断一天就停，不做补签。
"""

import hashlib
import json
import logging
from datetime import date, datetime, timedelta

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

import ai_client
import models
from database import get_db
from deps import get_current_user
from schemas import DayDot, StatsOut

logger = logging.getLogger("study-planner.stats")

router = APIRouter(prefix="/api/stats", tags=["7-进度"])

WEEKDAY_CN = ["一", "二", "三", "四", "五", "六", "日"]


def checked_dates(db: Session, user_id: int) -> set[date]:
    """取「已打卡的日期」集合。

    口径说明：以任务所属日期（task.task_date）为准，不是打卡动作的时间。
    原因：用户今天补做前天的任务，学习计划上完成的是「前天」那格，
    按 checkin_at 算会把三次补卡压成同一天，连续天数就永远是 1。
    task_date 为空的老数据才退回用 checkin_at 的日期。
    """
    rows = db.execute(
        select(models.Checkin.checkin_at, models.Task.task_date)
        .join(models.Task, models.Task.id == models.Checkin.task_id)
        .where(models.Checkin.user_id == user_id)
    ).all()
    out: set[date] = set()
    for at, task_date in rows:
        if isinstance(task_date, date):
            out.add(task_date)
        elif isinstance(at, datetime):
            out.add(at.date())
    return out


def calc_streak(checked: set[date], today: date) -> int:
    """连续打卡天数。今天没打就从昨天算起。"""
    cursor = today if today in checked else today - timedelta(days=1)
    streak = 0
    while cursor in checked:
        streak += 1
        cursor -= timedelta(days=1)
    return streak


@router.get("/overview", response_model=StatsOut, summary="总览：完成率 / 连续天数 / 一周圆点")
def overview(
    goal_id: int | None = Query(default=None, description="不传则统计该用户全部任务"),
    db: Session = Depends(get_db),
    user: models.User = Depends(get_current_user),
):
    today = date.today()

    task_stmt = select(models.Task).where(models.Task.user_id == user.id)
    if goal_id is not None:
        task_stmt = task_stmt.where(models.Task.goal_id == goal_id)
    tasks = list(db.scalars(task_stmt).all())

    total = len(tasks)
    done = sum(1 for t in tasks if t.status == "done")
    skipped = sum(1 for t in tasks if t.status == "skipped")
    pending = sum(1 for t in tasks if t.status == "pending")
    percent = round(done / total * 100, 1) if total else 0.0

    today_tasks = [t for t in tasks if t.task_date == today]
    today_done = sum(1 for t in today_tasks if t.status == "done")

    checked = checked_dates(db, user.id)
    streak = calc_streak(checked, today)

    # 真实学习时长：按结束时间落在今天 / 本周的已结算计时会话累加（秒）
    monday = today - timedelta(days=today.weekday())
    week_end = monday + timedelta(days=7)
    sessions = list(db.scalars(
        select(models.StudySession).where(
            models.StudySession.user_id == user.id,
            models.StudySession.status == "done",
            models.StudySession.ended_at != None,
        )
    ).all())
    today_study_seconds = 0
    week_study_seconds = 0
    for s in sessions:
        if not s.ended_at:
            continue
        d = s.ended_at.date() if isinstance(s.ended_at, datetime) else s.ended_at
        sec = int(s.accum_seconds or 0)
        if d == today:
            today_study_seconds += sec
        if monday <= d < week_end:
            week_study_seconds += sec

    week = []
    for i in range(6, -1, -1):
        d = today - timedelta(days=i)
        week.append(
            DayDot(
                date=d,
                weekday=WEEKDAY_CN[d.weekday()],
                checked=d in checked,
                is_today=(d == today),
            )
        )

    return StatsOut(
        total_tasks=total,
        done_tasks=done,
        skipped_tasks=skipped,
        pending_tasks=pending,
        percent=percent,
        streak=streak,
        today_done=today_done,
        today_total=len(today_tasks),
        today_study_seconds=today_study_seconds,
        week_study_seconds=week_study_seconds,
        week=week,
    )


class DailyAdviceOut(BaseModel):
    ok: bool
    headline: str = ""
    actions: list[str] = []
    note: str = ""
    mode: str = "real"
    message: str = ""
    fingerprint: str = ""


class AdviceFingerprintOut(BaseModel):
    fingerprint: str


def _daily_advice_context(db: Session, user: models.User) -> dict:
    """组装「今天这一天」的真实数据，供 DAILY_ADVICE 模板替换变量。"""
    today = date.today()
    tasks = list(db.scalars(
        select(models.Task).where(models.Task.user_id == user.id)
    ).all())
    goals = {
        g.id: g.title for g in db.scalars(
            select(models.Goal).where(models.Goal.user_id == user.id)
        ).all()
    }
    today_tasks = [t for t in tasks if t.task_date == today]
    today_tasks.sort(key=lambda t: (t.day_index, t.id))
    done_count = sum(1 for t in today_tasks if t.status == "done")

    status_cn = {"done": "已完成", "skipped": "已跳过", "pending": "待完成"}
    today_lines = []
    for t in today_tasks:
        parts = [
            f"第{t.day_index}天《{t.title}》",
            f"目标：{goals.get(t.goal_id, '未命名目标')}",
            f"状态：{status_cn.get(t.status, t.status)}",
            f"预计：{t.est_minutes}分钟",
        ]
        if t.content:
            parts.append(f"内容：{t.content[:300]}")
        if t.acceptance:
            parts.append(f"验收：{t.acceptance[:200]}")
        today_lines.append("；".join(parts))

    behind = [t for t in tasks if t.task_date and t.task_date < today and t.status != "done"]
    behind.sort(key=lambda t: (t.task_date or today, t.day_index, t.id))
    behind_lines = [
        f"{goals.get(t.goal_id, '未命名目标')} 第{t.day_index}天《{t.title}》"
        f"（原定 {t.task_date.isoformat()}，{status_cn.get(t.status, t.status)}）"
        for t in behind[:20]
    ]

    sessions = list(db.scalars(
        select(models.StudySession).where(
            models.StudySession.user_id == user.id,
            models.StudySession.status == "done",
            models.StudySession.ended_at != None,
        )
    ).all())
    study_seconds = sum(
        int(s.accum_seconds or 0) for s in sessions
        if s.ended_at and (s.ended_at.date() if isinstance(s.ended_at, datetime) else s.ended_at) == today
    )

    progress_lines = []
    for gid, title in goals.items():
        gtasks = [t for t in tasks if t.goal_id == gid]
        gdone = sum(1 for t in gtasks if t.status == "done")
        progress_lines.append(f"{title}：已完成 {gdone}/{len(gtasks)} 项")

    return {
        "today": f"{today.isoformat()}（星期{WEEKDAY_CN[today.weekday()]}）",
        "todayTasks": "\n".join(today_lines) if today_lines else "无",
        "doneCount": str(done_count),
        "totalCount": str(len(today_tasks)),
        "behindTasks": "\n".join(behind_lines) if behind_lines else "无",
        "studySeconds": str(study_seconds),
        "goalProgress": "\n".join(progress_lines) if progress_lines else "无",
    }


def _advice_fingerprint(db: Session, user: models.User) -> str:
    """输入指纹：当天真实数据 + 生效提示词 + 生效模型的哈希。

    只要其中任何一样变化，指纹就变，前端缓存立刻失效重新问 AI，绝不显示旧建议。
    """
    payload = _daily_advice_context(db, user)
    tpl = db.scalar(
        select(models.PromptTemplate).where(
            models.PromptTemplate.code == "DAILY_ADVICE",
            models.PromptTemplate.status == "enabled",
        )
    )
    payload["tpl"] = (tpl.content or "") if tpl else ""
    cfg = ai_client.resolve_model_config(db, user_id=user.id)
    payload["model"] = "|".join(str(x or "") for x in (cfg.name, cfg.model, cfg.base_url))
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:20]


@router.get("/daily-advice/fingerprint", response_model=AdviceFingerprintOut, summary="今日建议输入指纹")
def daily_advice_fingerprint(
    db: Session = Depends(get_db),
    user: models.User = Depends(get_current_user),
):
    return AdviceFingerprintOut(fingerprint=_advice_fingerprint(db, user))


@router.post("/daily-advice", response_model=DailyAdviceOut, summary="今日 AI 学习建议")
def daily_advice(
    db: Session = Depends(get_db),
    user: models.User = Depends(get_current_user),
):
    """按当天真实数据调用 AI，生成今天该做什么。模板：DAILY_ADVICE。"""
    ctx = _daily_advice_context(db, user)
    user_prompt = (
        f"当天日期：{ctx['today']}\n"
        f"今日任务清单：\n{ctx['todayTasks']}\n"
        f"已完成数：{ctx['doneCount']}，今日总数：{ctx['totalCount']}\n"
        f"按天数欠下的任务：\n{ctx['behindTasks']}\n"
        f"今日真实学习秒数：{ctx['studySeconds']}\n"
        f"各目标进度：\n{ctx['goalProgress']}\n\n"
        "请按系统要求输出建议。"
    )

    def _mock():
        if ctx["todayTasks"] == "无":
            return {
                "headline": "今天还没有排到任务，先建立一个可执行的起点。",
                "actions": ["去「我的目标」新建目标并上传资料，生成一份按天计划，再开始第一天的任务。"],
                "note": "无",
            }
        first = ctx["todayTasks"].split("\n")[0]
        actions = [f"今天先做 {first}。"]
        if ctx["behindTasks"] != "无":
            actions.insert(0, f"按天数顺序先补 {ctx['behindTasks'].splitlines()[0]}，不要跳过直接做后面的。")
        return {
            "headline": f"今天共 {ctx['totalCount']} 项任务，已完成 {ctx['doneCount']} 项。",
            "actions": actions,
            "note": "配置真实模型后将由 AI 生成更具体的建议。",
        }

    result = ai_client.ask_json(
        "", user_prompt, _mock,
        db=db,
        prompt_code="DAILY_ADVICE",
        business_type="daily_advice",
        prompt_variables=ctx,
        user_id=user.id,
    )
    if not result.ok or not isinstance(result.data, dict):
        return DailyAdviceOut(ok=False, message=result.error or "AI 返回的内容无法使用", mode=result.mode)
    data = result.data
    headline = str(data.get("headline") or "").strip()
    actions = [str(x).strip() for x in (data.get("actions") or []) if str(x).strip()]
    note = str(data.get("note") or "").strip()
    if not headline or not actions:
        return DailyAdviceOut(ok=False, message="AI 没有给出有效建议", mode=result.mode)
    return DailyAdviceOut(
        ok=True, headline=headline, actions=actions[:5], note=note,
        mode=result.mode, fingerprint=_advice_fingerprint(db, user),
    )

