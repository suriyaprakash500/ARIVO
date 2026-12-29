"""Simplified E2B(R3)-inspired HL7 v3 XML builder.

Generates illustrative ICSR XML structures for demonstration purposes.
Output is NOT validated against official ICH E2B(R3) or FDA gateway XSDs.
"""

from __future__ import annotations

import re
import uuid
from datetime import datetime, timezone
from xml.dom import minidom
from xml.etree.ElementTree import Element, SubElement, tostring

FDA_RECEIVER_OID = "2.16.840.1.113883.3.989.2.1.3.12"
SENDER_OID = "2.16.840.1.113883.3.989.2.1.3.1"
HL7_NAMESPACE = "urn:hl7-org:v3"
MEDDRA_OID = "2.16.840.1.113883.6.163"
GENDER_CODE_SYSTEM = "2.16.840.1.113883.5.1"

_DOSE_PATTERN = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*([a-zA-Zµμ/]+)")


def build_e2b_xml(report_data: dict) -> str:
    now = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    msg_id = str(uuid.uuid4())

    root = Element("MCCI_IN200100UV01")
    root.set("xmlns", HL7_NAMESPACE)
    root.set("xmlns:xsi", "http://www.w3.org/2001/XMLSchema-instance")
    root.set("ITSVersion", "XML_1.0")

    _add_id(root, msg_id, SENDER_OID)

    creation_time = SubElement(root, "creationTime")
    creation_time.set("value", now)

    interaction_id = SubElement(root, "interactionId")
    interaction_id.set("root", "2.16.840.1.113883.1.6")
    interaction_id.set("extension", "MCCI_IN200100UV01")

    proc_code = SubElement(root, "processingCode")
    proc_code.set("code", "P")

    proc_mode = SubElement(root, "processingModeCode")
    proc_mode.set("code", "T")

    accept_ack = SubElement(root, "acceptAckCode")
    accept_ack.set("code", "AL")

    receiver = SubElement(root, "receiver")
    receiver.set("typeCode", "RCV")
    recv_device = SubElement(receiver, "device")
    recv_device.set("classCode", "DEV")
    recv_device.set("determinerCode", "INSTANCE")
    _add_id(recv_device, "FDA", FDA_RECEIVER_OID)

    sender = SubElement(root, "sender")
    sender.set("typeCode", "SND")
    send_device = SubElement(sender, "device")
    send_device.set("classCode", "DEV")
    send_device.set("determinerCode", "INSTANCE")
    _add_id(send_device, "PHARMACORP", SENDER_OID)

    cap = SubElement(root, "controlActProcess")
    cap.set("classCode", "CACT")
    cap.set("moodCode", "EVN")

    subject = SubElement(cap, "subject")
    subject.set("typeCode", "SUBJ")

    inv_event = SubElement(subject, "investigationEvent")
    inv_event.set("classCode", "INVSTG")
    inv_event.set("moodCode", "EVN")

    sr = report_data.get("safety_report", {})
    _add_id(inv_event, sr.get("case_id", msg_id), SENDER_OID)

    code = SubElement(inv_event, "code")
    code.set("code", sr.get("report_type", "1"))
    code.set("codeSystem", "2.16.840.1.113883.3.989.2.1.1.2")

    reporter_type = sr.get("reporter_type", "")
    if reporter_type:
        author = SubElement(inv_event, "author")
        author.set("typeCode", "AUT")
        assigned = SubElement(author, "assignedEntity")
        assigned.set("classCode", "ASSIGNED")
        reporter_code = SubElement(assigned, "code")
        reporter_code.set("displayName", reporter_type)

    _add_observation(inv_event, "seriousness", sr.get("seriousness", "Non-Serious"))

    patient_data = sr.get("patient", {})
    record_target = SubElement(inv_event, "recordTarget")
    record_target.set("typeCode", "RCT")
    patient_role = SubElement(record_target, "patientRole")
    patient_role.set("classCode", "PAT")
    patient = SubElement(patient_role, "patient")

    age = patient_data.get("age")
    if age is not None:
        _add_observation_value(patient, "age", str(age), "a")
    else:
        _add_null_flavor(patient, "age")

    admin_gender = SubElement(patient, "administrativeGenderCode")
    admin_gender.set("codeSystem", GENDER_CODE_SYSTEM)
    sex_map = {"M": "1", "F": "2"}
    sex = patient_data.get("sex", "UNK")
    if sex in sex_map:
        admin_gender.set("code", sex_map[sex])
    else:
        admin_gender.set("nullFlavor", "UNK")

    weight = patient_data.get("weight_kg")
    if weight is not None:
        _add_observation_value(patient, "weight", str(weight), "kg")
    else:
        _add_null_flavor(patient, "weight")

    for reaction in sr.get("reactions", []):
        component = SubElement(inv_event, "component")
        component.set("typeCode", "COMP")
        obs = SubElement(component, "adverseEventAssessment")
        obs.set("classCode", "OBS")
        obs.set("moodCode", "EVN")

        react_code = SubElement(obs, "code")
        react_code.set("code", reaction.get("meddra_code", ""))
        react_code.set("codeSystem", MEDDRA_OID)
        react_code.set("displayName", reaction.get("meddra_pt", ""))

        if reaction.get("onset_date"):
            onset = SubElement(obs, "effectiveTime")
            onset_low = SubElement(onset, "low")
            onset_low.set("value", reaction["onset_date"].replace("-", ""))

        outcome_el = SubElement(obs, "outboundRelationship")
        outcome_el.set("typeCode", "OUTC")
        outcome_obs = SubElement(outcome_el, "observation")
        outcome_val = SubElement(outcome_obs, "value")
        outcome_val.set("xsi:type", "CE")
        outcome_val.set("code", _map_outcome(reaction.get("outcome", "Unknown")))

    for drug in sr.get("drugs", []):
        component = SubElement(inv_event, "component")
        component.set("typeCode", "COMP")
        sub_admin = SubElement(component, "substanceAdministration")
        sub_admin.set("classCode", "SBADM")
        sub_admin.set("moodCode", "EVN")

        consumable = SubElement(sub_admin, "consumable")
        manuf_product = SubElement(consumable, "manufacturedProduct")
        manuf_mat = SubElement(manuf_product, "manufacturedMaterial")
        drug_name = SubElement(manuf_mat, "name")
        drug_name.text = drug.get("name", "")

        batch_number = drug.get("batch_number", "")
        if batch_number:
            lot = SubElement(manuf_mat, "lotNumberText")
            lot.text = batch_number

        if drug.get("route"):
            route_el = SubElement(sub_admin, "routeCode")
            route_el.set("displayName", drug["route"])

        dose = drug.get("dose", "")
        if dose:
            _add_dose_quantity(sub_admin, dose)

        if drug.get("indication"):
            ind_el = SubElement(sub_admin, "inboundRelationship")
            ind_el.set("typeCode", "RSON")
            ind_obs = SubElement(ind_el, "observation")
            ind_obs.set("classCode", "OBS")
            ind_obs.set("moodCode", "EVN")
            ind_code = SubElement(ind_obs, "code")
            ind_code.set("code", "indication")
            ind_val = SubElement(ind_obs, "value")
            ind_val.set("xsi:type", "CE")
            ind_val.set("displayName", drug["indication"])

        char_el = SubElement(sub_admin, "inboundRelationship")
        char_el.set("typeCode", "CHAR")
        char_obs = SubElement(char_el, "observation")
        char_val = SubElement(char_obs, "value")
        char_val.set("xsi:type", "CE")
        char_val.set("code", drug.get("characterization", "1"))

    narrative = sr.get("narrative_summary", "")
    if narrative:
        component = SubElement(inv_event, "component")
        component.set("typeCode", "COMP")
        section = SubElement(component, "section")
        text = SubElement(section, "text")
        text.text = narrative

    raw_xml = tostring(root, encoding="unicode")
    return minidom.parseString(raw_xml).toprettyxml(indent="  ", encoding=None)


def _add_dose_quantity(parent: Element, dose: str) -> None:
    dose_qty = SubElement(parent, "doseQuantity")
    match = _DOSE_PATTERN.match(dose)
    if match:
        dose_qty.set("value", match.group(1))
        dose_qty.set("unit", match.group(2))
        if dose[match.end():].strip():
            original_text = SubElement(dose_qty, "originalText")
            original_text.text = dose
    else:
        dose_qty.set("nullFlavor", "OTH")
        original_text = SubElement(dose_qty, "originalText")
        original_text.text = dose


def _add_id(parent: Element, extension: str, root_oid: str) -> None:
    id_el = SubElement(parent, "id")
    id_el.set("root", root_oid)
    id_el.set("extension", extension)


def _add_observation(parent: Element, name: str, value: str) -> None:
    component = SubElement(parent, "component")
    component.set("typeCode", "COMP")
    obs = SubElement(component, "observation")
    obs.set("classCode", "OBS")
    obs.set("moodCode", "EVN")
    code = SubElement(obs, "code")
    code.set("code", name)
    val = SubElement(obs, "value")
    val.text = value


def _add_observation_value(parent: Element, name: str, value: str, unit: str) -> None:
    obs = SubElement(parent, "subjectOf")
    obs_inner = SubElement(obs, "observation")
    code = SubElement(obs_inner, "code")
    code.set("code", name)
    val = SubElement(obs_inner, "value")
    val.set("xsi:type", "PQ")
    val.set("value", value)
    val.set("unit", unit)


def _add_null_flavor(parent: Element, name: str) -> None:
    obs = SubElement(parent, "subjectOf")
    obs_inner = SubElement(obs, "observation")
    code = SubElement(obs_inner, "code")
    code.set("code", name)
    val = SubElement(obs_inner, "value")
    val.set("nullFlavor", "NI")


def _map_outcome(outcome: str) -> str:
    mapping = {
        "Recovered": "1",
        "Recovering": "2",
        "Not Recovered": "3",
        "Fatal": "4",
        "Unknown": "5",
    }
    return mapping.get(outcome, "5")
