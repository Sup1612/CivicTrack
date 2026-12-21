# Privacy (OWNER: M1)

| Data | Where | Protection | Retention |
|---|---|---|---|
| Phone number | `raters.phone_enc` | AES-256-GCM (`CT_PHONE_ENC_KEY_HEX`) | wiped 90 days after the rater's last ticket closes (`retention_job`) |
| Phone identity | `raters.phone_hash` | HMAC-SHA256 with a salt that rotates every 90 days; the lookup matches the current and previous salt | kept (pseudonymous) |
| SMS/IVR bodies | `channel_messages.body_enc` | AES-GCM | same as phone |
| Photos | MinIO `ct-media` | EXIF stripped, faces blurred (YuNet, falls back to Haar), **original deleted**; fails closed if no face detector is available | life of the ticket |
| Location samples (signal) | `evidence` | consent required (`/v1/consents`); revoking it nulls lon/lat and deletes media | until revoked |
| Staff access | `staff_access_log` | every authenticated staff read is logged | 1 year |

- Logs: phone-like numbers are masked by the structlog scrubber (`core/telemetry.py`).
- Citizens authenticate as a device or by OTP; they never get staff scopes. SSE filters events by role.
- Ground-truth `truth_*` fields from the synthetic generator are never loaded into the database (`seed_synthetic.py`; CI greps for them).
- Key rotation: re-encrypt `phone_enc` with the new key in a one-off job. Changing `CT_PHONE_HASH_SALT` breaks the link to old hashes.
