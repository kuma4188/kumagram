import json
import logging
import os
from urllib.parse import urlparse
from py_vapid import Vapid
from pywebpush import webpush, WebPushException
from sqlalchemy.orm import Session
from app.models import PushSubscription
from app.config import settings

logger = logging.getLogger(__name__)

VAPID_PEM_PATH = "/app/data/vapid_private.pem"


def send_push_to_user(
    db: Session,
    target_user_id: int,
    title: str,
    body: str,
    url: str = "/feed",
):
    if not settings.VAPID_PUBLIC_KEY or not os.path.exists(VAPID_PEM_PATH):
        return

    subscriptions = (
        db.query(PushSubscription)
        .filter(PushSubscription.user_id == target_user_id)
        .all()
    )
    if not subscriptions:
        return

    payload = json.dumps({
        "title": title,
        "body": body,
        "url": url,
    })

    vapid = Vapid.from_file(VAPID_PEM_PATH)
    expired_ids = []

    for sub in subscriptions:
        subscription_info = {
            "endpoint": sub.endpoint,
            "keys": {
                "p256dh": sub.p256dh,
                "auth": sub.auth,
            },
        }
        parsed = urlparse(sub.endpoint)
        audience = f"{parsed.scheme}://{parsed.netloc}"
        vapid_headers = vapid.sign({"aud": audience, "sub": settings.VAPID_SUBJECT})

        try:
            webpush(
                subscription_info=subscription_info,
                data=payload,
                headers=vapid_headers,
            )
        except WebPushException as ex:
            status_code = getattr(ex.response, "status_code", None)
            if status_code in (404, 410):
                expired_ids.append(sub.id)
            else:
                logger.warning(f"WebPush failed for sub {sub.id}: {ex}")
        except Exception as ex:
            logger.warning(f"Unexpected WebPush error for sub {sub.id}: {ex}")

    if expired_ids:
        db.query(PushSubscription).filter(PushSubscription.id.in_(expired_ids)).delete(
            synchronize_session=False
        )
        db.commit()
