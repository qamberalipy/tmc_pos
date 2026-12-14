def get_active_shift(user_id):
    from app.models.shift import ShiftSession
    from app.extensions import db
    from datetime import datetime, timezone, timedelta
    shift = ShiftSession.query.filter_by(user_id=user_id, status='Open').first()
    if shift:
        st = shift.start_time
        if st and st.tzinfo is None:
            st = st.replace(tzinfo=timezone.utc)
        if st and (datetime.now(timezone.utc) - st) > timedelta(hours=15):
            shift.end_time = shift.start_time + timedelta(hours=15)
            shift.status = 'Closed'
            db.session.commit()
            return None
    return shift


def close_stale_shifts(max_hours=15):
    """Auto-closes any Open shift older than `max_hours` (at start_time + max_hours)."""
    from app.models.shift import ShiftSession
    from app.extensions import db
    from datetime import datetime, timezone, timedelta

    closed = 0
    try:
        now_utc = datetime.now(timezone.utc)
        cutoff = timedelta(hours=max_hours)
        threshold_utc = now_utc - cutoff
        stale_shifts = ShiftSession.query.filter(
            ShiftSession.status == 'Open',
            ShiftSession.start_time.isnot(None),
            ShiftSession.start_time < threshold_utc,
        ).all()
        for s in stale_shifts:
            s.end_time = s.start_time + cutoff
            s.status = 'Closed'
            closed += 1
        if closed:
            db.session.commit()
    except Exception:
        db.session.rollback()
    return closed
