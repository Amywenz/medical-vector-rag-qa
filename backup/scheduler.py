# -*- coding: utf-8 -*-
"""备份容器常驻进程：APScheduler 每天 ``BACKUP_CRON_HOUR`` 点执行备份。

容器里以 ``python -m backup.scheduler`` 启动，与 api 容器共用同一镜像、不同 command。
宿主备选：macOS launchd / Windows 任务计划程序调用同一函数。
"""
from __future__ import annotations

import signal
import threading
import time
from pathlib import Path

from apscheduler.schedulers.background import BackgroundScheduler

import config
from backup.backup import last_status, run_backup
from log_utils import log_event

_stop = threading.Event()


def job() -> None:
    try:
        result = run_backup(reason="cron")
        log_event("backup", "info", f"定时备份 status={result.get('status')} "
                                    f"package={result.get('package')}")
    except Exception as exc:              # 定时任务不能因单次失败退出
        log_event("backup", "error", f"定时备份失败：{exc}")


def start() -> None:
    ready = Path("/tmp/medqa-backup-ready" if config.ROOT == Path("/app") else
                 config.BACKUP_DIR / ".scheduler-ready")
    ready.unlink(missing_ok=True)
    sched = BackgroundScheduler(timezone="Asia/Shanghai")
    sched.add_job(job, "cron", hour=config.BACKUP_CRON_HOUR, minute=0, id="daily_backup",
                  max_instances=1, coalesce=True)
    sched.start()
    ready.touch()
    log_event("backup", "info", f"备份调度已启动 cron={config.BACKUP_CRON_HOUR:02d}:00 "
                                f"dry_run={config.BACKUP_DRY_RUN} repo={bool(config.BACKUP_REPO)}")
    log_event("backup", "info", f"上次状态={last_status().get('status')}")

    def _shutdown(*_):
        ready.unlink(missing_ok=True)
        _stop.set()

    signal.signal(signal.SIGTERM, _shutdown)
    signal.signal(signal.SIGINT, _shutdown)
    while not _stop.is_set():
        time.sleep(5)
    sched.shutdown(wait=False)
    log_event("backup", "info", "备份调度已停止")


if __name__ == "__main__":
    start()
