"""Regression and contract tests for ARIVO."""

from __future__ import annotations

import json
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from arivo.agents import critic, dossier_structuring, pv_e2b, qms_extraction, regulatory_assessment, supervisor
from arivo.api import routes
from arivo.api.app import create_app
from arivo.models.assessment import AssessmentNarrative
from arivo.models.change_control import ChangeControl
from arivo.models.dossier import DMCSSection, DossierDraft
from arivo.tools import regulatory_rules, veeva_client
from arivo.tools.e2b_builder import FDA_RECEIVER_OID, HL7_NAMESPACE, SENDER_OID, build_e2b_xml
from arivo.tools.e2b_validator import validate_e2b_xml

_HL7_NS = {"hl7": HL7_NAMESPACE}
_MOCK_PATH = Path(__file__).resolve().parent.parent / "arivo" / "data" / "mock_change_controls.json"


def _load_record(cc_id: str) -> dict:
    resp = veeva_client.query_change_control(cc_id)
    assert resp["responseStatus"] == "SUCCESS"
    return resp["data"][0]


def _make_fake_narrative() -> AssessmentNarrative:
    return AssessmentNarrative(
        gap_analysis="Gap analysis aligned to deterministic guidance.",
        strategy_summary="Submit per deterministic filing pathway.",
    )


def _make_fake_dossier() -> DossierDraft:
    return DossierDraft(
        section_2_3_2="Control strategy summary.",
        section_2_3_4="Development justification summary.",
        core_quality_information="Core quality information summary.",
        drug_substance=DMCSSection(
            description="DS description.",
            manufacture="DS manufacture.",
            control="DS control.",
            storage="DS storage.",
        ),
        drug_product=DMCSSection(
            description="DP description.",
            manufacture="DP manufacture.",
            control="DP control.",
            storage="DP storage.",
        ),
        validation_data="Validation data summary.",
        batch_analyses="Batch analyses summary.",
        technical_reports="Technical reports summary.",
    )


def _mock_llm_factory(structured_output):
    structured = MagicMock()
    structured.invoke.return_value = structured_output
    llm = MagicMock()
    llm.with_structured_output.return_value = structured
    return llm


def _classifier_input(record: dict) -> str:
    return "\n".join(filter(None, [
        record.get("description", ""),
        f"Current state: {record.get('current_state', '')}",
        f"Proposed state: {record.get('proposed_state', '')}",
        f"Justification: {record.get('justification', '')}",
    ]))


def _material_role(record: dict) -> str:
    roles = []
    for key in ("current_site", "proposed_site"):
        role = (record.get(key) or {}).get("role", "")
        if role and role not in roles:
            roles.append(role)
    return ", ".join(roles)


class TestMockScenarios:
    def test_all_fixtures_validate_against_model(self):
        records = json.loads(_MOCK_PATH.read_text(encoding="utf-8"))
        assert len(records) == 4
        for rec in records:
            model = ChangeControl.model_validate(rec)
            for prod in model.affected_products:
                assert prod.application_number == prod.nda_number
                assert prod.application_number

    @pytest.mark.parametrize(
        ("cc_id", "guidance_prefix", "level", "filing", "ema_expected"),
        [
            ("CC-2025-001", "FDA Post-Approval Changes — 21 CFR 314.70", 3, "PAS", "Type II Variation"),
            ("CC-2025-002", "SUPAC-IR", 1, "Annual Report", "Not applicable"),
            ("CC-2025-003", "FDA Post-Approval Changes — 21 CFR 314.70", 3, "PAS", "Type II Variation"),
            ("CC-2025-004", "FDA Post-Approval Changes — 21 CFR 314.70", 2, "CBE-30", "Not applicable"),
        ],
    )
    def test_mock_scenario_classifications(self, cc_id, guidance_prefix, level, filing, ema_expected):
        record = _load_record(cc_id)
        product = record["affected_products"][0]
        result = regulatory_rules.classify_supac(
            change_category=record["change_category"],
            dosage_form=product["dosage_form"],
            change_description=_classifier_input(record),
            material_role=_material_role(record),
        )
        assert result["guidance"].startswith(guidance_prefix)
        assert result["level"] == level
        assert result["filing_type"] == filing
        assert result["required_tests"]
        assert result["documentation_required"]
        assert result["level_description"]

        with patch("arivo.agents.regulatory_assessment.get_llm", return_value=_mock_llm_factory(_make_fake_narrative())):
            out = regulatory_assessment.regulatory_assessment_node({"qms_data": record})
        assert out["regulatory_assessment"]["ema"]["variation_type"] == ema_expected

    def test_cc_001_api_has_no_ivrt_or_dissolution_attachment(self):
        record = _load_record("CC-2025-001")
        assert "API_Site_Comparability_Report.pdf" in record["attachments"]
        assert "Comparative_Dissolution_Study.pdf" not in record["attachments"]
        result = regulatory_rules.classify_supac(
            record["change_category"],
            record["affected_products"][0]["dosage_form"],
            _classifier_input(record),
            material_role=_material_role(record),
        )
        assert not any("ivrt" in t.lower() for t in result["required_tests"])

    def test_cc_002_special_coarse_grade_text(self):
        record = _load_record("CC-2025-002")
        serialized = json.dumps(record)
        assert "silicified" not in serialized.lower()
        assert "Special Coarse Grade" in record["description"]
        assert "Special Coarse Grade" in record["proposed_state"]

    def test_cc_003_far_and_secondary_reaction(self):
        record = _load_record("CC-2025-003")
        assert record["deviation"]["field_alert_report"] == "FAR-2025-001 (21 CFR 314.81(b)(1))"
        assert "Recall Initiated" in record["deviation"]["batch_disposition"]
        assert "Internal alert limit" in record["deviation"]["analytical_results"]["endotoxin_lal"]
        assert any(r["meddra_pt"] == "Pyrexia" for r in record["adverse_event"]["secondary_reactions"])


class TestRegulatoryRulesBoundaries:
    def test_utf8_rules_load(self):
        regulatory_rules._SUPAC_RULES = None
        regulatory_rules._EMA_RULES = None
        rules = regulatory_rules._load_supac()
        assert "multi_change_rule" in rules
        assert "≤5%" in json.dumps(rules, ensure_ascii=False)

    @pytest.mark.parametrize(
        "description",
        [
            "Process adjustment with no OOS events observed.",
            "Process update with zero contamination detected.",
            "Minor process review; avoid recall scenarios.",
        ],
    )
    def test_negation_prevents_process_escalation(self, description):
        res = regulatory_rules.classify_supac("Manufacturing Process", "Parenteral - Solution", f"Within approved ranges. {description}")
        assert res["level"] == 1

    def test_no_transfer_does_not_escalate_to_level_3(self):
        res = regulatory_rules.classify_supac("Site Change", "Semisolid - Cream", "Single facility update, no transfer required.")
        assert res["level"] == 1
        assert res["filing_type"] == "Annual Report"

    def test_boost_does_not_match_oos(self):
        res = regulatory_rules.classify_supac("Manufacturing Process", "Parenteral - Solution", "Within approved ranges to boost throughput.")
        assert res["level"] == 1

    @pytest.mark.parametrize("form", ["Modified Release Tablet", "Extended Release Capsule", "Sustained Release", "MR Tablet"])
    def test_modified_release_routes_to_general_ruleset(self, form):
        res = regulatory_rules.classify_supac("Manufacturing Process", form, "Within approved ranges.")
        assert "21 CFR 314.70" in res["guidance"]

    def test_excipient_thresholds(self):
        high = regulatory_rules.classify_supac("Components and Composition", "Solid Oral - Tablet", "Quantitative change >5% in filler.")
        assert high["level"] == 3
        assert high["filing_type"] == "PAS"

        moderate = regulatory_rules.classify_supac("Components and Composition", "Solid Oral - Tablet", "Excipient change <=5% w/w.")
        assert moderate["level"] == 2
        assert moderate["filing_type"] == "CBE-30"

        tech_grade = regulatory_rules.classify_supac("Components and Composition", "Solid Oral - Tablet", "Change in technical grade of excipient.")
        assert tech_grade["level"] == 2

    def test_scale_rules_across_guidances(self):
        ir = regulatory_rules.classify_supac("Scale", "Solid Oral - Tablet", "Scale-up beyond 10x pilot batch.")
        assert ir["guidance"].startswith("SUPAC-IR")
        assert ir["level"] == 2

        ss = regulatory_rules.classify_supac("Scale", "Semisolid - Cream", "Scale beyond 10x with different equipment design.")
        assert ss["guidance"].startswith("SUPAC-SS")
        assert ss["level"] == 3
        assert ss["filing_type"] == "PAS"

        gen = regulatory_rules.classify_supac("Scale", "Parenteral - Solution", "Routine scale change within validated range.")
        assert "21 CFR 314.70" in gen["guidance"]
        assert gen["level"] == 1

    def test_unknown_category_returns_manual_review(self):
        res = regulatory_rules.classify_supac("Unknown Weird Category", "Solid Oral - Tablet", "Some change.")
        assert res["filing_type"] == "Manual Review"
        assert res["level"] == 0
        assert res["guidance"] == "Unclassified — Manual Regulatory Review Required"
        assert res["level_description"]

    def test_supac_ss_site_levels(self):
        l1 = regulatory_rules.classify_supac("Site Change", "Semisolid - Cream", "Single facility, same equipment and SOPs.")
        l2 = regulatory_rules.classify_supac("Site Change", "Semisolid - Cream", "Same contiguous campus, same equipment and SOPs.")
        l2_adj = regulatory_rules.classify_supac("Site Change", "Semisolid - Cream", "Adjacent city blocks, same equipment.")
        l3 = regulatory_rules.classify_supac("Site Change", "Semisolid - Cream", "Different campus with significant equipment differences.")
        assert (l1["level"], l1["filing_type"]) == (1, "Annual Report")
        assert (l2["level"], l2["filing_type"]) == (2, "CBE-30")
        assert (l2_adj["level"], l2_adj["filing_type"]) == (2, "CBE-30")
        assert (l3["level"], l3["filing_type"]) == (3, "PAS")

    def test_fallback_guidance_name_matches_ruleset_used(self):
        fake_rules = json.loads(json.dumps(regulatory_rules._load_supac()))
        fake_rules["supac_ir"]["categories"].pop("scale")
        with patch.object(regulatory_rules, "_SUPAC_RULES", fake_rules):
            res = regulatory_rules.classify_supac("Scale", "Solid Oral - Tablet", "Routine batch scale.")
        assert "21 CFR 314.70" in res["guidance"]

    def test_apply_multi_change_rule_unknown_filing_is_highest_risk(self):
        items = [
            {"filing_type": "Annual Report"},
            {"filing_type": "Manual Review"},
            {"filing_type": "PAS"},
        ]
        assert regulatory_rules.apply_multi_change_rule(items)["filing_type"] == "Manual Review"


class TestE2BBuilderAndValidator:
    def test_valid_namespaced_and_non_namespaced_leaf_elements(self):
        report = {
            "safety_report": {
                "case_id": "CASE-1",
                "seriousness": "Serious",
                "reporter_type": "Healthcare Professional",
                "patient": {"age": 42, "sex": "UNK", "weight_kg": 70.5},
                "reactions": [{"meddra_pt": "Headache", "meddra_code": "10019211", "onset_date": "2025-06-28", "outcome": "Recovered"}],
                "drugs": [{
                    "name": "Drug X",
                    "dose": "500 mg twice daily",
                    "route": "Oral",
                    "indication": "Infection",
                    "batch_number": "LOT-42",
                    "characterization": "1",
                }],
                "narrative_summary": "Recovered cleanly.",
            }
        }
        xml = build_e2b_xml(report)
        validation = validate_e2b_xml(xml)
        assert validation["valid"] is True
        assert validation["errors"] == []

        root = ET.fromstring(xml)
        recv_id = root.find(".//hl7:receiver//hl7:id", _HL7_NS)
        send_id = root.find(".//hl7:sender//hl7:id", _HL7_NS)
        assert recv_id.get("root") == FDA_RECEIVER_OID
        assert recv_id.get("extension") == "FDA"
        assert send_id.get("root") == SENDER_OID
        assert send_id.get("extension") == "PHARMACORP"

        gender = root.find(".//hl7:administrativeGenderCode", _HL7_NS)
        assert gender.get("codeSystem") == "2.16.840.1.113883.5.1"
        assert gender.get("nullFlavor") == "UNK"

        dose = root.find(".//hl7:doseQuantity", _HL7_NS)
        assert dose.get("value") == "500"
        assert dose.get("unit") == "mg"
        assert dose.find("hl7:originalText", _HL7_NS).text == "500 mg twice daily"

        assert root.find(".//hl7:lotNumberText", _HL7_NS).text == "LOT-42"
        assert root.find(".//hl7:routeCode", _HL7_NS).get("displayName") == "Oral"
        assert root.find(".//hl7:inboundRelationship[@typeCode='RSON']//hl7:value", _HL7_NS).get("displayName") == "Infection"
        assert root.find(".//hl7:author//hl7:code", _HL7_NS).get("displayName") == "Healthcare Professional"

        no_ns_xml = xml.replace(f' xmlns="{HL7_NAMESPACE}"', "")
        assert validate_e2b_xml(no_ns_xml)["valid"] is True

    @pytest.mark.parametrize("bad_ct", ["2025", "20251340", "2025062812"])
    def test_invalid_creation_time_fails(self, bad_ct):
        xml = build_e2b_xml({"safety_report": {"patient": {"sex": "M"}}})
        root = ET.fromstring(xml)
        ct = root.find("hl7:creationTime", _HL7_NS)
        ct.set("value", bad_ct)
        res = validate_e2b_xml(ET.tostring(root, encoding="unicode"))
        assert res["valid"] is False
        assert any("creationTime" in e for e in res["errors"])

    def test_wrong_receiver_oid_fails(self):
        xml = build_e2b_xml({"safety_report": {"patient": {"sex": "F"}}})
        tampered = xml.replace(FDA_RECEIVER_OID, "1.2.3.4.5")
        res = validate_e2b_xml(tampered)
        assert res["valid"] is False
        assert any("Receiver OID" in e for e in res["errors"])

    def test_pv_e2b_node_emits_secondary_pyrexia_and_batch(self):
        record = _load_record("CC-2025-003")
        out = pv_e2b.pv_e2b_node({"qms_data": record})
        root = ET.fromstring(out["e2b_xml"])
        pts = [el.get("displayName") for el in root.findall(".//hl7:adverseEventAssessment/hl7:code", _HL7_NS)]
        assert "Injection site reaction" in pts
        assert "Pyrexia" in pts
        assert root.find(".//hl7:lotNumberText", _HL7_NS).text == "INJ-2025-0847"
        assert validate_e2b_xml(out["e2b_xml"])["valid"] is True


class TestCriticAndSupervisor:
    def _valid_state(self) -> dict:
        dossier = _make_fake_dossier()
        return {
            "qms_data": _load_record("CC-2025-002"),
            "has_adverse_event": False,
            "regulatory_assessment": {
                "supac": {"level": 1, "filing_type": "Annual Report"},
                "gap_analysis": "Complete gap analysis.",
                "strategy_summary": "Complete strategy.",
            },
            "dossier_sections": {
                "module_2_3": {
                    "section_2_3_2": dossier.section_2_3_2,
                    "section_2_3_4": dossier.section_2_3_4,
                    "core_quality_information": dossier.core_quality_information,
                },
                "module_3": {
                    "drug_substance": dossier.drug_substance.model_dump(),
                    "drug_product": dossier.drug_product.model_dump(),
                    "validation_data": dossier.validation_data,
                    "batch_analyses": dossier.batch_analyses,
                    "technical_reports": dossier.technical_reports,
                },
                "dmcs_compliance_notes": [],
            },
            "reflection_count": 0,
        }

    def test_empty_dmcs_fails_critic_and_routes_to_dossier(self):
        state = self._valid_state()
        state["dossier_sections"]["module_3"]["drug_product"]["storage"] = ""
        out = critic.critic_node(state)
        assert out["critic_pass"] is False
        assert out["retry_target"] == "dossier_structuring"
        assert any("drug_product.storage" in f for f in out["critic_feedback"])

    def test_e2b_error_fails_critic_and_routes_to_pv(self):
        state = self._valid_state()
        state["has_adverse_event"] = True
        state["e2b_xml"] = "<invalid>"
        out = critic.critic_node(state)
        assert out["critic_pass"] is False
        assert out["retry_target"] == "pv_e2b"
        assert any(f.startswith("E2B ERROR") for f in out["critic_feedback"])

    def test_missing_supac_routes_to_regulatory_assessment(self):
        state = self._valid_state()
        state["regulatory_assessment"].pop("supac")
        out = critic.critic_node(state)
        assert out["critic_pass"] is False
        assert out["retry_target"] == "regulatory_assessment"

        route = supervisor.supervisor_node({**state, **out})
        assert route["next_agent"] == "regulatory_assessment"

    def test_max_retries_escalate_to_error(self):
        state = self._valid_state()
        state["dossier_sections"]["module_3"]["validation_data"] = ""
        state["reflection_count"] = 2
        out = critic.critic_node(state)
        assert out["critic_pass"] is False
        assert out["status"] == "error"

        route = supervisor.supervisor_node({**state, **out})
        assert route["next_agent"] == "END"
        assert route["status"] == "error"

    def test_empty_adverse_event_does_not_loop(self):
        record = _load_record("CC-2025-002")
        record["adverse_event"] = {}
        with patch("arivo.agents.qms_extraction.veeva_client.query_change_control", return_value={"responseStatus": "SUCCESS", "data": [record]}):
            extracted = qms_extraction.qms_extraction_node({"change_control_id": "CC-2025-002"})
        assert extracted["has_adverse_event"] is False

        pv_out = pv_e2b.pv_e2b_node({"qms_data": record})
        assert pv_out["status"] == "error"
        route = supervisor.supervisor_node({**pv_out, "qms_data": record})
        assert route["next_agent"] == "END"
        assert route["status"] == "error"

    def test_llm_exception_halts_with_sanitized_error(self):
        record = _load_record("CC-2025-002")
        boom = MagicMock()
        boom.with_structured_output.return_value.invoke.side_effect = RuntimeError("secret-provider-detail")

        with patch("arivo.agents.regulatory_assessment.get_llm", return_value=boom):
            reg_out = regulatory_assessment.regulatory_assessment_node({"qms_data": record})
        assert reg_out["status"] == "error"
        assert "secret-provider-detail" not in json.dumps(reg_out, default=str)
        assert supervisor.supervisor_node(reg_out)["next_agent"] == "END"

        with patch("arivo.agents.dossier_structuring.get_llm", return_value=boom):
            dos_out = dossier_structuring.dossier_structuring_node({
                "qms_data": record,
                "regulatory_assessment": {"supac": {"level": 1, "filing_type": "Annual Report"}},
            })
        assert dos_out["status"] == "error"
        assert "secret-provider-detail" not in json.dumps(dos_out, default=str)
        assert supervisor.supervisor_node(dos_out)["next_agent"] == "END"


class TestFastAPI:
    def setup_method(self):
        routes._pipeline_runs.clear()

    def test_health_and_html_pages(self):
        app = create_app()
        with TestClient(app) as client:
            assert client.get("/health").json() == {"status": "ok"}
            assert client.get("/").status_code == 200
            for path in ("/pipeline/abc", "/review/abc", "/audit/abc"):
                resp = client.get(path)
                assert resp.status_code == 200

    def test_unknown_change_control_returns_404(self):
        app = create_app()
        with TestClient(app) as client:
            resp = client.post("/api/trigger", json={"change_control_id": "CC-NOPE"})
            assert resp.status_code == 404
            assert routes._pipeline_runs == {}

    def test_trigger_202_completes_and_approves(self):
        app = create_app()
        with (
            patch("arivo.agents.regulatory_assessment.get_llm", return_value=_mock_llm_factory(_make_fake_narrative())),
            patch("arivo.agents.dossier_structuring.get_llm", return_value=_mock_llm_factory(_make_fake_dossier())),
            TestClient(app) as client,
        ):
            trig = client.post("/api/trigger", json={"change_control_id": "CC-2025-002"})
            assert trig.status_code == 202
            run_id = trig.json()["run_id"]
            assert len(run_id) == 36

            deadline = time.monotonic() + 5.0
            state = None
            while time.monotonic() < deadline:
                state = client.get(f"/api/pipeline/{run_id}").json()
                if state["status"] != "running":
                    break
                time.sleep(0.05)

            assert state is not None
            assert state["status"] == "review"
            assert state["state"]["regulatory_assessment"]["ema"]["variation_type"] == "Not applicable"

            approve = client.post(f"/api/review/{run_id}/approve", json={"signer_name": "QA Lead"})
            assert approve.status_code == 200
            assert approve.json()["status"] == "approved"
            assert "not 21 CFR Part 11 compliant" in approve.json()["message"]

            audit = client.get(f"/api/audit/{run_id}").json()
            assert audit[-1]["signer"] == "QA Lead"
            assert audit[-1]["action"] == "ELECTRONIC_SIGNATURE"

    def test_xss_payload_escaped_in_templates(self):
        from urllib.parse import quote

        app = create_app()
        payload = "'><img src=x onerror=alert(1)>"
        encoded = quote(payload, safe="")
        with TestClient(app) as client:
            for prefix in ("/pipeline/", "/review/", "/audit/"):
                resp = client.get(f"{prefix}{encoded}")
                assert resp.status_code == 200
                assert "<img src=x onerror=alert(1)>" not in resp.text
                assert "\\u003cimg src=x onerror=alert(1)\\u003e" in resp.text
                assert "&lt;img src=x onerror=alert(1)&gt;" in resp.text
