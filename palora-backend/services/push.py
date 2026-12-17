"""Web Push delivery (VAPID). Subscriptions that the browser has revoked are removed."""
import json
import logging

from core.config import get_settings

log = logging.getLogger("palora.push")


def enabled() -> bool:
    s = get_settings()
    return bool(s.vapid_public_key and s.vapid_private_key)


def send(db, user_id: str, payload: dict) -> int:
    if not enabled():
        return 0
    from pywebpush import WebPushException, webpush

    s, sent = get_settings(), 0
    for sub in list(db.push_subscriptions.find({"user_id": user_id})):
        try:
            webpush(subscription_info=sub["subscription"], data=json.dumps(payload),
                    vapid_private_key=s.vapid_private_key, vapid_claims={"sub": s.vapid_subject}, ttl=86400)
            sent += 1
        except WebPushException as e:
            if e.response is not None and e.response.status_code in (404, 410):
                db.push_subscriptions.delete_one({"_id": sub["_id"]})
            else:
                log.warning("Push failed: %s", e)
        except Exception as e:
            log.warning("Push failed: %s", e)
    return sent
