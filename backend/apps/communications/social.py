"""Social posting provider interface (Facebook Page / Instagram).

Mirrors the WhatsApp provider pattern: which page/account is used is
pure configuration (env), never code, so Kamal can choose or change
pages later without a code change.

Safety defaults at every level:
- SOCIAL_POSTING_ENABLED=false (master switch) by default.
- FACEBOOK_POSTING_ENABLED / INSTAGRAM_POSTING_ENABLED=false per channel.
- SOCIAL_POSTING_MODE=dry_run by default: even when enabled, posts are
  only logged until mode is deliberately set to "live".

Live posting therefore requires master + channel + live mode +
page/account ID + token, all set explicitly in the environment.
"""
import json
import logging
import urllib.parse
import urllib.request
from dataclasses import dataclass

from django.conf import settings

logger = logging.getLogger(__name__)


@dataclass
class SocialPostResult:
    channel: str
    status: str  # posted | dry_run | skipped_disabled | skipped_no_image | failed
    external_id: str = ""
    error: str = ""


def _graph_post(path, params, token):
    """POST to the Meta Graph API; returns parsed JSON. Mocked in tests."""
    data = urllib.parse.urlencode(params).encode()
    req = urllib.request.Request(
        f"https://graph.facebook.com/{settings.META_GRAPH_API_VERSION}/{path}",
        data=data,
        headers={"Authorization": f"Bearer {token}",
                 "Content-Type": "application/x-www-form-urlencoded"},
        method="POST")
    with urllib.request.urlopen(req, timeout=20) as resp:  # noqa: S310 (fixed Meta host)
        return json.loads(resp.read().decode())


class ConsoleSocialProvider:
    """Dry-run provider: logs what would be posted, sends nothing."""

    def __init__(self, channel):
        self.channel = channel

    def post(self, text, image_url=None, link=None, tags=None):
        # Never log post text/tags (names) (issue #4): lengths/counts.
        logger.info("[social:dry-run] channel=%s text_len=%s has_image=%s "
                    "has_link=%s tag_count=%s",
                    self.channel, len(text or ""), bool(image_url),
                    bool(link), len(tags or []))
        return SocialPostResult(channel=self.channel, status="dry_run")


class FacebookGraphProvider:
    channel = "facebook"

    def __init__(self, page_id=None, token=None):
        # Per-program page/token when resolved from program config;
        # env values are the fallback (see resolution.py).
        self.page_id = page_id if page_id is not None else settings.FACEBOOK_PAGE_ID
        self.token = token if token is not None else settings.FACEBOOK_PAGE_ACCESS_TOKEN

    def post(self, text, image_url=None, link=None, tags=None):
        page_id, token = self.page_id, self.token
        if not (page_id and token):
            return SocialPostResult(self.channel, "failed",
                                    error="FACEBOOK_PAGE_ID / token not configured")
        try:
            if image_url:
                result = _graph_post(f"{page_id}/photos",
                                     {"url": image_url, "caption": text}, token)
            else:
                params = {"message": text}
                if link:
                    params["link"] = link
                result = _graph_post(f"{page_id}/feed", params, token)
            return SocialPostResult(self.channel, "posted",
                                    external_id=str(result.get("id", "")))
        except Exception as exc:  # posting must never break recognition flow
            return SocialPostResult(self.channel, "failed", error=str(exc)[:500])


class InstagramGraphProvider:
    channel = "instagram"

    def __init__(self, account_id=None, token=None):
        self.account_id = (account_id if account_id is not None
                           else settings.INSTAGRAM_BUSINESS_ACCOUNT_ID)
        self.token = token if token is not None else settings.INSTAGRAM_ACCESS_TOKEN

    def post(self, text, image_url=None, link=None, tags=None):
        account_id, token = self.account_id, self.token
        if not (account_id and token):
            return SocialPostResult(self.channel, "failed",
                                    error="INSTAGRAM_BUSINESS_ACCOUNT_ID / token not configured")
        if not image_url:
            # Instagram feed posts require media; text-only stays a draft
            # for manual posting rather than failing noisily.
            return SocialPostResult(self.channel, "skipped_no_image",
                                    error="Instagram requires an image")
        try:
            container = _graph_post(f"{account_id}/media",
                                    {"image_url": image_url, "caption": text}, token)
            published = _graph_post(f"{account_id}/media_publish",
                                    {"creation_id": container.get("id", "")}, token)
            return SocialPostResult(self.channel, "posted",
                                    external_id=str(published.get("id", "")))
        except Exception as exc:
            return SocialPostResult(self.channel, "failed", error=str(exc)[:500])


_CHANNELS = {
    "facebook": ("FACEBOOK_POSTING_ENABLED", FacebookGraphProvider),
    "instagram": ("INSTAGRAM_POSTING_ENABLED", InstagramGraphProvider),
}


def channel_enabled(channel, program=None):
    from .resolution import resolve_social

    return resolve_social(channel, program).source != "disabled"


def get_social_provider(channel, program=None):
    """Provider for a channel/program, or None when disabled.

    Resolution: program channel config first (supervisor-entered),
    then env config. Enabled + dry-run returns the console provider,
    so flipping switches on can never accidentally post live.
    """
    from .resolution import resolve_social

    config = resolve_social(channel, program)
    if config.source == "disabled":
        return None
    if not config.live:
        return ConsoleSocialProvider(channel)
    provider_cls = _CHANNELS[channel][1]
    return provider_cls(config.account_id, config.token)
