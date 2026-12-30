import datetime
from apscheduler.schedulers.background import BackgroundScheduler
from config import MAX_RETRY_ATTEMPTS, RETRY_DELAY_MINUTES
from database import SessionLocal, get_failed_attempts, Client, CallRecord
from notifications import alert_max_failed_attempts

scheduler = BackgroundScheduler()
scheduler.start()

def handle_call_failure(phone: str, client_name: str, dispatch_callback):
    """
    Called when a call finishes with 'no_answer', 'busy', or 'failed'.
    Tracks attempts in DB; schedules retry in 1 hour if attempts < 3, else triggers Telegram alert.
    """
    db = SessionLocal()
    try:
        failed_count = get_failed_attempts(db, phone)
        print(f"[Scheduler] Phone {phone} has {failed_count} failed attempt(s).")

        if failed_count < MAX_RETRY_ATTEMPTS:
            run_time = datetime.datetime.now() + datetime.timedelta(minutes=RETRY_DELAY_MINUTES)
            job_id = f"retry_{phone}_{failed_count + 1}"
            print(f"[Scheduler] Scheduling attempt #{failed_count + 1} for {phone} at {run_time.strftime('%H:%M:%S')}")
            
            scheduler.add_job(
                dispatch_callback,
                trigger="date",
                run_date=run_time,
                args=[phone, client_name],
                id=job_id,
                replace_existing=True
            )
        else:
            print(f"[Scheduler] Max retry attempts ({MAX_RETRY_ATTEMPTS}) reached for {phone}. Triggering alert.")
            alert_max_failed_attempts(phone, client_name, failed_count)
    finally:
        db.close()
