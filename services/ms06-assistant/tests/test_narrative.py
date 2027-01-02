"""The composer writes business answers in French from verified facts only."""

from datetime import UTC, datetime

from ms06_assistant.contracts import Fact, Source
from ms06_assistant.narrative import compose

NOW = datetime(2027, 1, 1, 12, tzinfo=UTC)


def fact(tool, data, service="ms04"):
    return Fact(
        source=Source(tool=tool, service=service, route="/v1/" + tool, retrieved_at=NOW.isoformat(), sha256="a" * 64),
        data=data,
    )


def model(product, algorithm, auroc, candidate=False, status="approved", fixture=False):
    return {
        "product": product,
        "algorithm": algorithm,
        "version": 1,
        "status": status,
        "fixture": fixture,
        "summary": {
            "candidate": candidate,
            "metrics": {"official": {"auroc": auroc, "recall": 0.9, "fpr": 0.1, "p95_ms": 120}},
            "objectives": {"auroc_min": 0.95, "recall_min": 0.9, "fpr_max": 0.1, "p95_ms_max": 2000},
            "scientific_qualification": "experimental_evaluation",
        },
    }


PRODUCTS = [
    {"code": "bottle", "mode": "experimental", "origin": "curated"},
    {"code": "screw", "mode": "diagnostic", "origin": "curated"},
    {"code": "qa_l15_x", "mode": "experimental", "origin": "custom"},
]
MODELS = [
    model("bottle", "patchcore", 0.99, True),
    model("bottle", "padim", 0.93),
    model("bottle", "baseline", 0.7),
    model("screw", "patchcore", 0.6, status="candidate"),
    model("qa_l15_x", "patchcore", 0.5, fixture=True),
]


def text(result):
    return " ".join(result.paragraphs + [" ".join(map(str, row)) for table in result.tables for row in table.rows])


def test_products_and_models_are_tabulated_without_qa_fixtures():
    result = compose(
        [fact("products", PRODUCTS), fact("models", MODELS)], "Quels produits sont disponibles et quels modèles ?", NOW
    )
    assert result.usable and len(result.tables) == 2
    assert "qa_l15" not in text(result) and "fixtures QA" in text(result)
    assert "Bouteille" in text(result) and "0.990" in text(result).replace(",", ".")
    assert any("Screw" in line and "NO-GO" in line for line in result.recommendations)


def test_bottle_comparison_explains_the_deployed_candidate_from_registry_facts():
    result = compose(
        [fact("models", MODELS)],
        "Compare PatchCore, PaDiM et la baseline pour Bottle. Pourquoi PatchCore est-il déployé ?",
        NOW,
    )
    body = text(result)
    assert "PatchCore" in body and "PaDiM" in body and "Vis" not in body
    assert "json" not in body.lower() and "éléments renvoyés" not in body


def test_alerts_give_cause_age_and_action_and_exclude_qa():
    alert = {
        "product": "bottle",
        "status": "open",
        "severity": "warning",
        "kind": "review_backlog",
        "first_seen": "2026-12-31T12:00:00+00:00",
        "detail": {"pending_review": 7, "oldest_pending_hours": 30, "limits": {"count": 5, "hours": 24}},
    }
    qa = dict(alert, product="qa_l15_x")
    result = compose([fact("alerts", [alert, qa], "ms05")], "Quelles alertes sont ouvertes ?", NOW)
    body = text(result)
    assert "7 inspections attendent" in body and "Retard de revue humaine" in body and "alertes de fixtures QA" in body
    assert any("Historique" in line for line in result.recommendations)


def test_inspections_flag_human_review_and_never_claim_conformity():
    rows = [
        {
            "product": "screw",
            "verdict": None,
            "created_at": "2026-12-31T10:00:00",
            "result": {"raw_score": 2.1, "image_threshold": 2.0, "decision": "human_review_required"},
        },
        {
            "product": "bottle",
            "verdict": "normal",
            "created_at": "2026-12-31T09:00:00",
            "result": {"raw_score": 0.1, "image_threshold": 0.5},
        },
    ]
    result = compose([fact("inspections", rows, "ms01")], "Analyse les dernières inspections", NOW)
    body = text(result)
    assert "1 est à réviser en priorité" in body and "Vis 1" in body
    assert "conforme" not in body.replace("conformité", "").replace("non conforme", "") or "pas" in body


def test_insufficient_forecast_is_not_an_answer():
    result = compose([fact("forecast", {"status": "insufficient_data"}, "ms05")], "Donne la prévision", NOW)
    assert not result.usable


def test_open_question_about_one_product_opens_with_a_synthesis_from_facts_only():
    kpis = [{"product": "bottle", "kpis": {"inspections": 73, "window_hours": 168, "pending_review": 73}}]
    alerts = [
        {
            "product": "bottle",
            "status": "open",
            "severity": "warning",
            "kind": "review_backlog",
            "first_seen": NOW.isoformat(),
        },
        {
            "product": "screw",
            "status": "open",
            "severity": "warning",
            "kind": "review_backlog",
            "first_seen": NOW.isoformat(),
        },
    ]
    deployed = dict(MODELS[0], status="DEPLOYED")
    facts = [fact("models", [deployed, *MODELS[1:3]]), fact("kpis", kpis, "ms05"), fact("alerts", alerts, "ms05")]
    result = compose(facts, "Fais-moi un état des lieux du produit Bottle", NOW)
    first = result.paragraphs[0]
    assert first.startswith("État des lieux de Bouteille")
    assert "PatchCore" in first and "73 inspections sur 168 h" in first and "1 alerte ouverte" in first
    assert "Vis" not in text(result).split("Alertes ouvertes")[0]  # the other product's alert is filtered out
    assert "jamais une conformité confirmée" in first


def test_synthesis_of_screw_keeps_its_restriction():
    facts = [
        fact("kpis", [{"product": "screw", "kpis": {"inspections": 5, "window_hours": 24}}], "ms05"),
        fact("alerts", [], "ms05"),
    ]
    assert "NO-GO" in compose(facts, "Bilan du produit screw", NOW).paragraphs[0]
