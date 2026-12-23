import asyncio

from app.core.config import get_settings
from app.core.resources import open_resources
from app.services.worker import process_review_job, run_worker


async def main() -> None:
    settings = get_settings()
    async with open_resources(settings) as resources:
        await run_worker(resources.redis, process_review_job)


if __name__ == "__main__":
    asyncio.run(main())
