import asyncio
from datetime import datetime
import logging

from app.core.database import SessionLocal
from app.services.email_service import (
    dispatch_due_periodic_summaries,
    process_pending_email_retries,
)

logger = logging.getLogger(__name__)


async def email_retry_loop(stop_event: asyncio.Event, interval_seconds: int = 60) -> None:
    """Periodically retry pending emails and dispatch deduplicated daily/weekly reports."""
    while not stop_event.is_set():
        try:
            with SessionLocal() as db:
                processed = process_pending_email_retries(db)
                if processed:
                    logger.info("Processed %d pending email retry job(s)", processed)
                # Run scheduled summary check after 19:00 local time (dedup_key guarantees <=1 per day/week)
                if datetime.now().hour >= 19:
                    dispatched = dispatch_due_periodic_summaries(db)
                    if dispatched:
                        logger.info("Dispatched %d scheduled summary report(s)", dispatched)
        except Exception as exc:
            logger.warning("Email retry worker error: %s", exc)

        try:
            await asyncio.wait_for(stop_event.wait(), timeout=interval_seconds)
        except asyncio.TimeoutError:
            continue
