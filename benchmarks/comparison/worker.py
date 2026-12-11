"""Start an independently scheduled worker using the same interpreter as the client."""

import asyncio
import sys

if __name__ == "__main__":
    engine = sys.argv[1]
    if engine == "hatchet":
        from hatchet_case import hatchet, join, single

        hatchet.worker("measure", slots=8, workflows=[single, join]).start()
    elif engine == "temporal":
        from temporal_case import work

        asyncio.run(work())
    elif engine == "ctrlstep":
        from ctrlstep_case import work

        asyncio.run(work())
    else:
        raise ValueError(engine)
