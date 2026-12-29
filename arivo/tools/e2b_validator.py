"""E2B(R3) XML structural validator."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from datetime import datetime

REQUIRED_ELEMENTS = [
    "id",
    "creationTime",
    "receiver",
    "sender",
    "controlActProcess",
]

FDA_RECEIVER_OID = "2.16.840.1.113883.3.989.2.1.3.12"
_HL7_NS = {"hl7": "urn:hl7-org:v3"}
_CREATION_TIME_RE = re.compile(r"^\d{8}(?:\d{4}|\d{6})?$")
_CREATION_TIME_FORMATS = {8: "%Y%m%d", 12: "%Y%m%d%H%M", 14: "%Y%m%d%H%M%S"}


def _namespaced_path(path: str) -> str:
    return "/".join(
        f"hl7:{part}" if part and part not in {".", ".."} else part
        for part in path.split("/")
    )


def _find(parent: ET.Element, path: str, ns: dict[str, str]) -> ET.Element | None:
    found = parent.find(path)
    if found is not None:
        return found
    return parent.find(_namespaced_path(path), ns)


def _findall(parent: ET.Element, path: str, ns: dict[str, str]) -> list[ET.Element]:
    found = parent.findall(path)
    if found:
        return found
    return parent.findall(_namespaced_path(path), ns)


def _is_valid_creation_time(value: str) -> bool:
    if not _CREATION_TIME_RE.match(value):
        return False
    fmt = _CREATION_TIME_FORMATS[len(value)]
    try:
        datetime.strptime(value, fmt)
    except ValueError:
        return False
    return True


def validate_e2b_xml(xml_string: str) -> dict:
    errors: list[str] = []
    warnings: list[str] = []

    try:
        root = ET.fromstring(xml_string)
    except ET.ParseError as e:
        return {"valid": False, "errors": [f"XML parse error: {e}"], "warnings": []}

    local_name = root.tag.split("}")[-1] if "}" in root.tag else root.tag
    if local_name != "MCCI_IN200100UV01":
        errors.append(f"Expected root element MCCI_IN200100UV01, got {local_name}")

    for elem_name in REQUIRED_ELEMENTS:
        if _find(root, elem_name, _HL7_NS) is None:
            errors.append(f"Missing required element: {elem_name}")

    receiver_id = _find(root, ".//receiver//id", _HL7_NS)
    if receiver_id is None:
        errors.append(f"Missing receiver id element (expected FDA OID {FDA_RECEIVER_OID})")
    else:
        oid = receiver_id.get("root", "")
        if oid != FDA_RECEIVER_OID:
            errors.append(f"Receiver OID '{oid}' does not match FDA OID ({FDA_RECEIVER_OID})")

    cap = _find(root, "controlActProcess", _HL7_NS)
    if cap is not None:
        inv_event = _find(cap, ".//investigationEvent", _HL7_NS)
        if inv_event is None:
            errors.append("Missing investigationEvent in controlActProcess")
        else:
            if _find(inv_event, "recordTarget", _HL7_NS) is None:
                errors.append("Missing recordTarget (patient data) in safety report")

            components = _findall(inv_event, "component", _HL7_NS)
            has_reaction = any(
                _find(c, "adverseEventAssessment", _HL7_NS) is not None
                for c in components
            )
            if not has_reaction:
                warnings.append("No adverse event assessment (reaction) found in report")

            has_drug = any(
                _find(c, "substanceAdministration", _HL7_NS) is not None
                for c in components
            )
            if not has_drug:
                warnings.append("No substance administration (drug) found in report")

    ct = _find(root, "creationTime", _HL7_NS)
    if ct is not None:
        ct_val = ct.get("value", "")
        if not _is_valid_creation_time(ct_val):
            errors.append(f"Invalid creationTime format: {ct_val}")

    return {
        "valid": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
    }
