"""Trading Daemon — FastAPI lifespan에 붙는 백그라운드 스케줄러 (초기: 단일 프로세스)."""
from datetime import datetime
from zoneinfo import ZoneInfo

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger

from db.database import SessionLocal
from db.models import Strategy
from trading.cycle import run_cycle

KST = ZoneInfo("Asia/Seoul")
_scheduler: BackgroundScheduler | None = None


def _in_market_hours(now: datetime | None = None) -> bool:
    now = now or datetime.now(KST)
    if now.weekday() >= 5:                    # 주말
        return False
    hm = now.hour * 60 + now.minute
    return 9 * 60 <= hm <= 15 * 60 + 20       # 09:00~15:20 KST
    # TODO: 거래소 휴장일 캘린더 테이블 연동


def _job():
    if not _in_market_hours():
        print("[daemon] 장 운영시간 아님 — 스킵")
        return
    result = run_cycle(trigger="scheduler")
    print(f"[daemon] cycle 완료: {result}")


def _reconcile_job():
    """장중 체결 정산 — 미체결 지정가를 방치하지 않도록 주기 실행."""
    try:
        from execution.fill_manager import reconcile_fills
        r = reconcile_fills(cancel_stale=True)
        if r["filled"] or r["canceled"] or r["errors"]:
            print(f"[daemon] reconcile: {r}")
        # 체결 여부를 확정 못 한 주문은 조용히 지나가면 안 된다 (원칙 3)
        if r.get("unconfirmed"):
            print(f"[daemon] ❗ 체결 확인 불가 {r['unconfirmed']}건 — "
                  f"계좌 직접 확인 필요: {r['errors']}")
    except Exception as e:
        print(f"[daemon] reconcile 실패: {e}")


def _backfill_job():
    """장 마감 후 가상 체결 성과 자동 백필 (Step 4 스크립트의 데몬 등록판)."""
    try:
        from scripts.backfill_outcomes import backfill
        backfill()
    except Exception as e:
        print(f"[daemon] backfill 실패: {e}")


def start_daemon() -> str:
    global _scheduler
    if _scheduler and _scheduler.running:
        return "already_running"
    with SessionLocal() as s:
        strat = s.query(Strategy).filter_by(is_active=True).first()
        cron = strat.rebalance_cron if strat else "0 10 * * 1-5"
    _scheduler = BackgroundScheduler(timezone=KST)
    _scheduler.add_job(_job, CronTrigger.from_crontab(cron), id="trade_cycle",
                       max_instances=1, coalesce=True)   # 중복 실행 금지
    # 매 거래일 16:10 KST: 사후 성과 백필 (사람이 버튼 누를 일이 아님)
    _scheduler.add_job(_backfill_job, CronTrigger.from_crontab("10 16 * * 1-5"),
                       id="outcome_backfill", max_instances=1, coalesce=True)
    # 장중(09~15시) 5분마다: 체결 정산 + 미체결 취소
    _scheduler.add_job(_reconcile_job, CronTrigger.from_crontab("*/5 9-15 * * 1-5"),
                       id="fill_reconcile", max_instances=1, coalesce=True)
    _scheduler.start()
    return (f"started (cycle: {cron} / reconcile: */5 9-15 / "
            f"backfill: 10 16 KST)")


def pause_daemon() -> str:
    if _scheduler and _scheduler.running:
        _scheduler.pause()
        return "paused"
    return "not_running"


def kill_daemon() -> str:
    """킬스위치 — 정지. (미체결 취소는 Step 5 주문 연동 시 여기에 추가)"""
    global _scheduler
    if _scheduler:
        _scheduler.shutdown(wait=False)
        _scheduler = None
        return "killed"
    return "not_running"


def daemon_status() -> dict:
    running = bool(_scheduler and _scheduler.running)
    next_run = None
    if running:
        job = _scheduler.get_job("trade_cycle")
        next_run = str(job.next_run_time) if job else None
    return {"running": running, "next_run": next_run}
