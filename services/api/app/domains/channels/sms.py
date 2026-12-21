"""OWNER: M1. SMS grammar + vendor-neutral gateway.

Grammar (case-insensitive, extra spaces ok, Kannada/Devanagari digits normalised):
    ATM <code> FAULT [<FAULT_CODE>]    -> report (fault defaults to OTHER; aliases like PUMP, POWER, PAY, RO, DRY)
    ATM <code> OK                      -> vote works
    ATM <code> BAD                     -> vote broken
Anything else -> help text in the detected language (Kannada script -> kn, Devanagari -> hi, else en)."""
from __future__ import annotations

import re
import uuid
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from civictrack_contracts import FaultCode

PROMPTS_DIR = Path(__file__).resolve().parent / "prompts"

FAULT_ALIASES: dict[str, FaultCode] = {
    **{f.value: f for f in FaultCode},
    "PUMP": FaultCode.PUMP_FAILURE, "MOTOR": FaultCode.PUMP_FAILURE,
    "POWER": FaultCode.POWER_FAILURE, "CURRENT": FaultCode.POWER_FAILURE,
    "PAY": FaultCode.PAYMENT_MODULE, "PAYMENT": FaultCode.PAYMENT_MODULE, "COIN": FaultCode.PAYMENT_MODULE,
    "CARD": FaultCode.PAYMENT_MODULE, "RO": FaultCode.FILTER_RO, "FILTER": FaultCode.FILTER_RO,
    "DRY": FaultCode.SOURCE_DRY, "NOWATER": FaultCode.SOURCE_DRY, "LEAK": FaultCode.LEAK,
    "BROKEN": FaultCode.VANDALISM, "DAMAGE": FaultCode.VANDALISM,
}
_DIGITS = str.maketrans("೦೧೨೩೪೫೬೭೮೯०१२३४५६७८९", "01234567890123456789")
_RX = re.compile(r"^\s*ATM\s+([A-Z0-9]{6})\s+(FAULT|OK|BAD)(?:\s+([A-Z_]+))?\s*$")


@dataclass
class SmsCommand:
    action: str  # report | works | broken | invalid
    code: str | None = None
    fault_code: FaultCode | None = None
    lang: str = "en"


def detect_lang(text: str) -> str:
    if re.search(r"[ಀ-೿]", text):
        return "kn"
    if re.search(r"[ऀ-ॿ]", text):
        return "hi"
    return "en"


def parse(text: str) -> SmsCommand:
    lang = detect_lang(text)
    norm = text.translate(_DIGITS).upper().replace("-", " ")
    m = _RX.match(norm)
    if not m:
        return SmsCommand("invalid", lang=lang)
    code, verb, extra = m.group(1), m.group(2), m.group(3)
    if verb == "FAULT":
        if extra is not None and extra not in FAULT_ALIASES:
            return SmsCommand("invalid", code=code, lang=lang)
        return SmsCommand("report", code=code, fault_code=FAULT_ALIASES.get(extra or "OTHER", FaultCode.OTHER),
                          lang=lang)
    if extra is not None:
        return SmsCommand("invalid", code=code, lang=lang)
    return SmsCommand("works" if verb == "OK" else "broken", code=code, lang=lang)


@lru_cache(maxsize=8)
def prompts(lang: str) -> dict[str, str]:
    p = PROMPTS_DIR / f"{lang}.yaml"
    if not p.is_file():
        p = PROMPTS_DIR / "en.yaml"
    return dict(yaml.safe_load(p.read_text(encoding="utf-8")))


def prompt(lang: str, key: str, **kw: Any) -> str:
    text = prompts(lang).get(key) or prompts("en")[key]
    return text.format(**kw)


# ------------------------------------------------------------------------------------------------ gateways
@dataclass
class InboundSms:
    sender: str
    text: str
    vendor_ref: str | None = None
    received_raw: dict[str, Any] = field(default_factory=dict)


class SmsGateway(ABC):
    name = "abstract"

    @abstractmethod
    async def send(self, to: str, text: str) -> str:
        """Send an SMS; return vendor message reference."""

    @abstractmethod
    def parse_inbound(self, payload: dict[str, Any]) -> InboundSms:
        """Turn a vendor webhook payload into an InboundSms."""


class SandboxGateway(SmsGateway):
    """Dev/demo gateway: nothing leaves the box. Outbox kept in memory for tests and the webhook simulator."""

    name = "sandbox"

    def __init__(self) -> None:
        self.sent: list[tuple[str, str, str]] = []

    async def send(self, to: str, text: str) -> str:
        ref = f"sbx-{uuid.uuid4().hex[:12]}"
        self.sent.append((to, text, ref))
        return ref

    def parse_inbound(self, payload: dict[str, Any]) -> InboundSms:
        return InboundSms(sender=str(payload["from"]), text=str(payload["text"]),
                          vendor_ref=payload.get("id"), received_raw={})


class _StubVendor(SmsGateway):
    """Vendor adapters are stubs until DLT/template approvals land [VERIFY each vendor's current API]."""

    async def send(self, to: str, text: str) -> str:  # pragma: no cover
        raise NotImplementedError(f"{self.name} adapter not configured")

    def parse_inbound(self, payload: dict[str, Any]) -> InboundSms:
        keys = {"exotel": ("From", "Body"), "gupshup": ("mobile", "text"), "twilio": ("From", "Body")}[self.name]
        return InboundSms(sender=str(payload[keys[0]]), text=str(payload[keys[1]]))


class ExotelGateway(_StubVendor):
    name = "exotel"


class GupshupGateway(_StubVendor):
    name = "gupshup"


class TwilioGateway(_StubVendor):
    name = "twilio"


GATEWAYS: dict[str, type[SmsGateway]] = {"sandbox": SandboxGateway, "exotel": ExotelGateway,
                                         "gupshup": GupshupGateway, "twilio": TwilioGateway}
_gateway: SmsGateway | None = None


def get_gateway() -> SmsGateway:
    global _gateway
    if _gateway is None:
        _gateway = SandboxGateway()
    return _gateway


def set_gateway(g: SmsGateway) -> None:
    global _gateway
    _gateway = g
