import logging

logger = logging.getLogger(__name__)


async def send_message(profile_url: str, message: str) -> bool:
    logger.info("LinkedIn send stub: url=%s", profile_url)
    return True
