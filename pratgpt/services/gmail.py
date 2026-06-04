import logging

logger = logging.getLogger(__name__)


async def send_email(to: str, subject: str, body: str) -> bool:
    logger.info("Gmail send stub: to=%s subject=%s", to, subject)
    return True


async def check_replies(sent_addresses: list[str]) -> list[dict]:
    logger.info("Gmail poll stub: checking %d addresses", len(sent_addresses))
    return []
