"""Command line entry point.

python -m app.cli serve              # web panel + API + scheduler (every 2h)
python -m app.cli worker             # scheduler only (production: separate process)
python -m app.cli run [--models k..] # one cycle now
python -m app.cli recompute          # re-classify + re-price stored ads after editing config/*.yaml
python -m app.cli init-db
"""

from __future__ import annotations

import argparse

from app.db import init_db
from app.logging_setup import setup_logging
from app.settings import get_settings


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="priceofmobile", description="پایش قیمت آیفون در دیوار")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_serve = sub.add_parser("serve", help="run web panel + API")
    p_serve.add_argument("--host", default="127.0.0.1")
    p_serve.add_argument("--port", type=int, default=8000)
    p_serve.add_argument("--reload", action="store_true")
    p_serve.add_argument("--no-scheduler", action="store_true")

    sub.add_parser("worker", help="run the scheduler only (blocking)")

    p_run = sub.add_parser("run", help="run one scrape + pricing cycle now")
    p_run.add_argument("--models", nargs="*", help="only these model keys (e.g. iphone-13-pro-max)")

    sub.add_parser("recompute", help="re-classify stored ads with current rules and re-price")
    sub.add_parser("init-db", help="create database tables")

    args = parser.parse_args(argv)
    settings = get_settings()
    setup_logging(settings.log_level)
    init_db()

    if args.cmd == "serve":
        import os

        import uvicorn

        if args.no_scheduler:
            os.environ["POM_SCHEDULER_ENABLED"] = "false"
            get_settings.cache_clear()
        uvicorn.run(
            "app.main:app",
            host=args.host,
            port=args.port,
            reload=args.reload,
            log_level=settings.log_level.lower(),
        )
    elif args.cmd == "worker":
        import signal

        from app.jobs import mark_own_runs_interrupted, recover_interrupted_runs
        from app.scheduler import start_scheduler

        def _term(*_):
            raise SystemExit(0)

        signal.signal(signal.SIGTERM, _term)  # docker/systemd stop → clean shutdown below
        recover_interrupted_runs()
        try:
            start_scheduler(settings, blocking=True)
        finally:
            mark_own_runs_interrupted()
    elif args.cmd == "run":
        from app.jobs import run_cycle

        run_id = run_cycle(trigger="cli", only_models=args.models or None)
        print(f"run id: {run_id}")
    elif args.cmd == "recompute":
        from app.jobs import recompute

        run_id = recompute()
        print(f"run id: {run_id}" if run_id else "skipped: a scrape cycle is running in this process")
    elif args.cmd == "init-db":
        print("database ready:", settings.database_url)


if __name__ == "__main__":
    main()
