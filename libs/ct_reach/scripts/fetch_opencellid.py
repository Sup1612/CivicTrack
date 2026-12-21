"""OpenCelliD towers for India. Needs a free key from opencellid.org in the environment variable OPENCELLID_TOKEN.
Run: uv run python libs/ct_reach/scripts/fetch_opencellid.py
Licence CC BY-SA 4.0: public datasets derived from it must carry the same licence."""

from datetime import UTC, datetime

from download import fetch, secret

token, today = secret("OPENCELLID_TOKEN"), datetime.now(UTC).date().isoformat()
for mcc in (404, 405):  # India's two mobile country codes
    address = f"https://opencellid.org/ocid/downloads?type=mcc&file={mcc}.csv.gz"
    fetch(
        f"{address}&token={token}", f"opencellid_{mcc}_{today}.csv.gz", "opencellid", today, "CC BY-SA 4.0",
        public_url=address,
    )  # fmt: skip
