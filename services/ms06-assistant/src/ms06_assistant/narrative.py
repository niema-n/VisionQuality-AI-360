# ruff: noqa: E501  (French business prose: long literal sentences are kept whole)
"""Compose French business answers from verified facts.

The local model only plans the consultations and describes what is visible on an image. Every figure, name and status of an answer
is written here, from the projected facts, so that nothing in a sentence can be invented by the model. QA fixtures are never
presented as business products. A score under a threshold is never described as a conformity.
"""

import math
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime

from .contracts import Fact, Table

REVIEW = "Faire vérifier les observations et leur contexte par une personne habilitée."
SCREW_REVIEW = "Screw exige une révision humaine. La qualification prédictive reste NO-GO."
NOT_CONFORMITY = "Un score sous le seuil n’est jamais une conformité confirmée."

BUSINESS = {
    "bottle": "Bouteille",
    "metal_nut": "Écrou métallique",
    "screw": "Vis",
    "toothbrush": "Brosse à dents",
    "ceramic_cap": "Capsule en céramique",
}
ALGORITHM = {"patchcore": "PatchCore", "padim": "PaDiM", "baseline": "Baseline classique"}
STATUS = {"DEPLOYED": "Déployé (expérimental)", "APPROVED": "Approuvé", "EVALUATED": "Évalué"}
MODE = {"diagnostic": "Diagnostic (NO-GO scientifique)", "experimental": "Expérimental"}
ORIGIN = {"mvtec_ad": "MVTec AD", "custom": "Personnalisé", "synthetic": "Synthétique"}
QUALIFICATION = {
    "diagnostic_only": "diagnostic seulement, aucune décision automatique",
    "retrospective_evidence": "preuves rétrospectives, confirmation indépendante absente",
    "experimental_evaluation": "évaluation expérimentale sur données synthétiques",
    "predictive_no_go": "NO-GO prédictif, revue humaine obligatoire",
}
DECISION = {
    "human_review_required": "Revue humaine obligatoire",
    "experimental_anomaly": "Anomalie signalée (expérimental)",
    "experimental_no_anomaly": "Sous le seuil du modèle",
}
VERDICT = {None: "En attente", "normal": "Normal (révisé)", "defect": "Défaut confirmé", "unresolved": "Indécidable"}
SEVERITY = {"critical": "Critique", "warning": "Avertissement", "info": "Information"}
LIMITS = [
    (
        re.compile(r"Independent confirmation and industrial criteria absent"),
        "confirmation indépendante et critères industriels absents",
    ),
    (
        re.compile(r"human review required and experimental deployment blocked"),
        "revue humaine obligatoire et déploiement expérimental bloqué",
    ),
    (re.compile(r"primary FPR exceeds (\d+)\.(\d+)"), r"le FPR de la cohorte primaire dépasse \1,\2"),
]
PRODUCT_WORDS = {
    "bottle": r"bottle|bouteille",
    "metal_nut": r"metal[ _]nut|[ée]crou",
    "screw": r"screw|\bvis\b",
    "toothbrush": r"toothbrush|brosse",
    "ceramic_cap": r"ceramic[ _]cap|capsule",
}
MAX_ROWS = 12


def fr(value, digits=3):
    return f"{value:.{digits}f}".replace(".", ",")


def number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def is_qa(code):
    return str(code).startswith("qa_")


def name(code):
    return BUSINESS.get(code, str(code).replace("_", " ").capitalize())


def limitation_fr(text):
    for pattern, replacement in LIMITS:
        text = pattern.sub(replacement, text)
    return text


def focus(question):
    """Business products the question names, so a comparison can be restricted to them."""
    lower = question.lower()
    return [code for code, words in PRODUCT_WORDS.items() if re.search(words, lower)]


def age(iso, now):
    try:
        hours = (now - datetime.fromisoformat(iso)).total_seconds() / 3600
    except (TypeError, ValueError):
        return "—"
    return f"{round(hours)} h" if hours < 48 else f"{round(hours / 24)} j"


@dataclass
class Composition:
    paragraphs: list[str] = field(default_factory=list)
    tables: list[Table] = field(default_factory=list)
    recommendations: list[str] = field(default_factory=list)
    limitations: list[str] = field(default_factory=list)
    usable: bool = False

    def add(self, *paragraphs):
        self.paragraphs.extend(paragraphs)
        self.usable = True

    def recommend(self, line):
        if line not in self.recommendations:
            self.recommendations.append(line)


def compose(facts: list[Fact], question: str, now=None) -> Composition:
    now = now or datetime.now(UTC)
    by_tool = {fact.source.tool: fact.data for fact in facts}
    out = Composition()
    named = focus(question)
    if "models" in by_tool or "products" in by_tool:
        models_section(out, by_tool.get("products"), by_tool.get("models"), named)
    if "alerts" in by_tool:
        alerts_section(out, by_tool["alerts"], now, named)
    if "inspections" in by_tool:
        inspections_section(out, by_tool["inspections"], named)
    if "inspection" in by_tool:
        inspections_section(out, [by_tool["inspection"]], named)
    if "kpis" in by_tool:
        kpis_section(out, by_tool["kpis"], named)
    if "datasets" in by_tool:
        datasets_section(out, by_tool["datasets"])
    if "forecast" in by_tool:
        forecast_section(out, by_tool["forecast"])
    if "vision_models" in by_tool:
        vision_section(out, by_tool["vision_models"], named)
    if "image_inference" in by_tool:
        specialist_section(out, by_tool["image_inference"])
    if len(named) == 1 and len({"models", "kpis", "alerts", "inspections"} & set(by_tool)) >= 2:
        summary = synthesis(by_tool, named[0], now)
        if summary:
            out.paragraphs.insert(0, summary)
    return out


def synthesis(by_tool, code, now):
    """One opening paragraph for an open question about a product, built only from the facts read."""
    parts = []
    models = [m for m in by_tool.get("models") or [] if isinstance(m, dict) and m.get("product") == code]
    deployed = [m for m in models if m.get("status") == "DEPLOYED"]
    if deployed:
        best = deployed[0]
        figure = (official(best) or {}).get("auroc")
        parts.append(
            f"le modèle déployé en environnement expérimental est {ALGORITHM.get(best.get('algorithm'), best.get('algorithm'))}"
            + (f" (AUROC officiel {fr(figure)})" if number(figure) else "")
        )
    elif models:
        parts.append(f"{len(models)} modèles sont enregistrés, aucun n’est déployé")
    elif "models" in by_tool:
        parts.append("aucun modèle n’est enregistré")
    rows = [r for r in by_tool.get("kpis") or [] if isinstance(r, dict) and r.get("product") == code]
    if rows:
        k = rows[0].get("kpis") or {}
        if number(k.get("inspections")):
            text = f"{k['inspections']} inspections sur {k.get('window_hours', '?')} h"
            if number(k.get("pending_review")):
                text += f", dont {k['pending_review']} en attente de révision humaine"
            parts.append(text)
    alerts = [a for a in by_tool.get("alerts") or [] if isinstance(a, dict) and a.get("product") in {code, "all", None}]
    if "alerts" in by_tool:
        opened = [a for a in alerts if a.get("status") == "open"]
        parts.append(
            f"{len(opened)} alerte{'s' if len(opened) > 1 else ''} ouverte{'s' if len(opened) > 1 else ''}"
            if opened
            else "aucune alerte ouverte"
        )
    if not parts:
        return ""
    line = f"État des lieux de {name(code)} : " + " ; ".join(parts) + "."
    if code == "screw":
        line += " " + SCREW_REVIEW
    return line + " " + NOT_CONFORMITY


def table(out, title, columns, rows, note=None):
    if rows:
        out.tables.append(
            Table(title=title, columns=columns, rows=[[str(cell) for cell in row] for row in rows], note=note)
        )


# ---- products and models ------------------------------------------------------------------------------------------------------------


def official(model):
    summary = model.get("summary") or {}
    metrics = summary.get("metrics") or {}
    return metrics.get("official") or metrics.get("primary") or metrics.get("evaluation") or {}


def metric(model, key, digits=3):
    value = official(model).get(key)
    return fr(value, digits) if number(value) else "—"


def models_section(out, products, models, named):
    products = products if isinstance(products, list) else []
    models = models if isinstance(models, list) else []
    business_products = [row for row in products if not is_qa(row.get("code"))]
    hidden = len(products) - len(business_products)
    business_models = [row for row in models if not row.get("fixture") and not is_qa(row.get("product"))]
    hidden_models = len(models) - len(business_models)
    if named:
        business_models = [row for row in business_models if row.get("product") in named]
        business_products = [row for row in business_products if row.get("code") in named]
    if business_products:
        table(
            out,
            "Produits métier disponibles",
            ["Produit", "Code", "Mode", "Origine", "Modèles enregistrés"],
            [
                [
                    name(row["code"]),
                    row["code"],
                    MODE.get(row.get("mode"), row.get("mode", "—")),
                    ORIGIN.get(row.get("origin"), row.get("origin", "—")),
                    sum(1 for model in business_models if model.get("product") == row["code"]) if models else "—",
                ]
                for row in business_products
            ],
        )
        names = ", ".join(f"{name(row['code'])} ({row['code']})" for row in business_products)
        if named:
            out.add(
                f"Produit{'s' if len(business_products) > 1 else ''} concerné{'s' if len(business_products) > 1 else ''} : {names}."
            )
        else:
            out.add(
                f"{len(business_products)} produit{'s' if len(business_products) > 1 else ''} métier "
                f"{'sont disponibles' if len(business_products) > 1 else 'est disponible'} : {names}."
            )
        without = [
            name(row["code"])
            for row in business_products
            if models and not any(m.get("product") == row["code"] for m in business_models)
        ]
        if without:
            out.add("Sans modèle enregistré : " + ", ".join(without) + ".")
    if business_models:
        rows = sorted(business_models, key=lambda m: (str(m.get("product")), -(official(m).get("auroc") or 0)))
        table(
            out,
            "Modèles du registre par produit",
            ["Produit", "Algorithme", "Version", "Statut", "AUROC", "Rappel", "FPR", "Latence P95 (ms)", "Candidat"],
            [
                [
                    name(m["product"]),
                    ALGORITHM.get(m.get("algorithm"), m.get("algorithm", "—")),
                    f"v{m.get('version', '?')}",
                    STATUS.get(m.get("status"), m.get("status", "—")),
                    metric(m, "auroc"),
                    metric(m, "recall"),
                    metric(m, "fpr"),
                    metric(m, "p95_ms", 0),
                    "Oui" if (m.get("summary") or {}).get("candidate") is True else "Non",
                ]
                for m in rows
            ],
            note="Métriques de l’évaluation officielle du registre MS04 (cohorte primaire à défaut).",
        )
        if not business_products:
            out.add(f"{len(business_models)} modèles du registre concernent les produits demandés.")
        for code in dict.fromkeys(m["product"] for m in rows):
            comparison(out, code, [m for m in rows if m["product"] == code], len(named) == 1)
    elif models and not business_products:
        out.add("Le registre ne contient aucun modèle métier pour ce périmètre.")
    if hidden or hidden_models:
        out.add(
            f"{hidden + hidden_models} éléments de fixtures QA (créés par les essais automatiques) sont exclus de cette réponse métier."
        )
    if any(m.get("product") == "screw" for m in business_models):
        out.recommend(SCREW_REVIEW)


def comparison(out, code, rows, detailed):
    """Compare the models of one product and say, from registry facts only, why one of them is the deployed candidate."""
    if len(rows) < 2 and not detailed:
        return
    ranked = [m for m in rows if number(official(m).get("auroc"))]
    best = max(ranked, key=lambda m: official(m)["auroc"], default=None)
    chosen = next((m for m in rows if (m.get("summary") or {}).get("candidate") is True), None)
    deployed = next((m for m in rows if m.get("status") == "DEPLOYED"), None)
    lines = []
    if ranked:
        lines.append(
            "AUROC officiel : "
            + " · ".join(
                f"{ALGORITHM.get(m['algorithm'], m['algorithm'])} {fr(official(m)['auroc'])}"
                for m in sorted(ranked, key=lambda m: -official(m)["auroc"])
            )
            + "."
        )
    if deployed:
        label = ALGORITHM.get(deployed["algorithm"], deployed["algorithm"])
        why = f"{label} est le modèle déployé en environnement expérimental pour {name(code)}"
        if chosen is deployed:
            why += " et le registre le désigne comme candidat"
        if best is deployed and len(ranked) > 1:
            why += " ; il obtient le meilleur AUROC officiel"
        lines.append(why + ".")
        failed = objectives_failed(deployed)
        if failed:
            lines.append("Objectifs du registre non atteints : " + " ; ".join(failed) + ".")
        elif official(deployed):
            lines.append(
                "Les objectifs du registre (AUROC, rappel, FPR, latence) sont atteints sur l’évaluation officielle."
            )
        lines.append(
            "Cette consultation ne contient pas le motif rédigé du déploiement : il figure dans l’historique de déploiement de ML Studio."
        )
    elif chosen:
        lines.append(
            f"{ALGORITHM.get(chosen['algorithm'], chosen['algorithm'])} est désigné candidat par le registre, mais aucun modèle n’est déployé."
        )
    summary = (deployed or chosen or rows[0]).get("summary") or {}
    if summary.get("scientific_qualification"):
        lines.append(
            "Qualification scientifique : "
            + QUALIFICATION.get(summary["scientific_qualification"], summary["scientific_qualification"])
            + "."
        )
    if summary.get("limitations"):
        lines.append("Limite déclarée : " + limitation_fr(str(summary["limitations"])) + ".")
    if lines:
        out.add(f"{name(code)} : " + " ".join(lines))


def objectives_failed(model):
    goals = (model.get("summary") or {}).get("objectives") or {}
    data = official(model)
    checks = [
        ("auroc_min", "auroc", "AUROC", ">="),
        ("recall_min", "recall", "rappel", ">="),
        ("fpr_max", "fpr", "FPR", "<="),
        ("p95_ms_max", "p95_ms", "latence P95", "<="),
    ]
    failed = []
    for goal, key, label, operator in checks:
        limit, value = goals.get(goal), data.get(key)
        if number(limit) and number(value) and (value < limit if operator == ">=" else value > limit):
            failed.append(
                f"{label} {fr(value, 0 if key == 'p95_ms' else 3)} contre {'au moins' if operator == '>=' else 'au plus'} {fr(limit, 0 if key == 'p95_ms' else 3)}"
            )
    return failed


# ---- alerts, inspections, indicators --------------------------------------------------------------------------------------------------


def advice(alert):
    detail = alert.get("detail") if isinstance(alert.get("detail"), dict) else {}
    if alert.get("kind") == "review_backlog":
        pending, hours = detail.get("pending_review"), detail.get("oldest_pending_hours")
        limits = detail.get("limits") if isinstance(detail.get("limits"), dict) else {}
        cause = f"{pending if number(pending) else 'Des'} inspections attendent une révision humaine"
        if number(hours):
            cause += f", la plus ancienne depuis {round(hours)} h"
        if number(limits.get("count")) and number(limits.get("hours")):
            cause += f" (limites : {limits['count']} inspections ou {limits['hours']} h)"
        return (
            "Retard de revue humaine",
            cause + ".",
            "Réviser les inspections en attente dans « Historique & révisions ».",
        )
    if alert.get("kind") == "source_unavailable":
        return (
            "Source de données indisponible",
            "MS05 n’a pas pu joindre la source d’inspections ; ses rapports reposent sur des faits en cache.",
            "Vérifier l’état de MS01 ; l’alerte se résout au retour de la source.",
        )
    return (
        str(alert.get("title", "Alerte")),
        f"Type d’alerte non détaillé par MS05 ({alert.get('kind', 'inconnu')}).",
        "Consulter le détail de l’alerte avant toute décision.",
    )


def alerts_section(out, alerts, now, named=()):
    alerts = alerts if isinstance(alerts, list) else []
    if named:  # an alert of all products still concerns the product asked for
        alerts = [a for a in alerts if a.get("product") in {*named, "all", None}]
    business = [a for a in alerts if not is_qa(a.get("product"))]
    hidden = len(alerts) - len(business)
    opened = [a for a in business if a.get("status") == "open"]
    closed = len(business) - len(opened)
    if opened:
        rank = {"critical": 0, "warning": 1}
        opened.sort(key=lambda a: (rank.get(a.get("severity"), 2), str(a.get("first_seen"))))
        rows = []
        for alert in opened:
            title, cause, action = advice(alert)
            rows.append(
                [
                    name(alert["product"]) if alert.get("product") not in {None, "all"} else "Tous",
                    SEVERITY.get(alert.get("severity"), alert.get("severity")),
                    title,
                    cause,
                    age(alert.get("first_seen"), now),
                ]
            )
            out.recommend(action)
        table(out, "Alertes ouvertes", ["Produit", "Gravité", "Type", "Cause", "Ouverte depuis"], rows)
        kinds = dict.fromkeys(advice(a)[0] for a in opened)
        out.add(
            f"{len(opened)} alerte{'s' if len(opened) > 1 else ''} ouverte{'s' if len(opened) > 1 else ''} ({', '.join(kinds)}). "
            "Aucune action automatique n’est déclenchée : chaque alerte attend une décision humaine."
        )
    else:
        out.add("Aucune alerte ouverte sur les produits métier.")
    if closed:
        out.add(
            f"{closed} alerte{'s' if closed > 1 else ''} résolue{'s' if closed > 1 else ''} ou acquittée{'s' if closed > 1 else ''} non détaillée{'s' if closed > 1 else ''}."
        )
    if hidden:
        out.add(f"{hidden} alertes de fixtures QA sont exclues.")


def needs_review(row):
    result = row.get("result") if isinstance(row.get("result"), dict) else {}
    if row.get("verdict") is not None:
        return False
    return (
        row.get("product") == "screw"
        or result.get("decision") == "human_review_required"
        or result.get("above_threshold") is True
    )


def inspections_section(out, rows, named):
    rows = [r for r in rows if isinstance(r, dict)]
    business = [r for r in rows if not is_qa(r.get("product"))]
    if named:
        business = [r for r in business if r.get("product") in named]
    hidden = len(rows) - len(business) if not named else 0
    if not business:
        out.add("Aucune inspection métier dans cette consultation.")
        return
    flagged = [r for r in business if needs_review(r)]
    reviewed = sum(1 for r in business if r.get("verdict") is not None)
    business = flagged + [r for r in business if not needs_review(r)]  # priority cases first, order otherwise kept
    table(
        out,
        "Dernières inspections",
        ["Date", "Produit", "Score", "Seuil", "Décision du modèle", "Révision", "Priorité"],
        [
            [
                str(r.get("created_at", "—"))[:16].replace("T", " "),
                name(r.get("product")),
                fr((r.get("result") or {}).get("raw_score"), 3)
                if number((r.get("result") or {}).get("raw_score"))
                else "—",
                fr((r.get("result") or {}).get("image_threshold"), 3)
                if number((r.get("result") or {}).get("image_threshold"))
                else "—",
                DECISION.get((r.get("result") or {}).get("decision"), "—"),
                VERDICT.get(r.get("verdict"), str(r.get("verdict"))),
                "Prioritaire" if needs_review(r) else "—",
            ]
            for r in business[:MAX_ROWS]
        ],
        note=f"{min(MAX_ROWS, len(business))} lignes sur {len(business)} ; priorité = sans verdict humain et Screw, revue obligatoire ou score au-dessus du seuil.",
    )
    by_product = {}
    for row in flagged:
        by_product[row["product"]] = by_product.get(row["product"], 0) + 1
    detail = ", ".join(f"{name(code)} {count}" for code, count in by_product.items())
    out.add(
        f"Sur les {len(business)} dernières inspections métier, {reviewed} ont un verdict humain : "
        f"{'aucune n’est encore validée, toutes' if not reviewed else 'les autres'} attendent une révision. "
        f"{len(flagged)} {'est' if len(flagged) == 1 else 'sont'} à réviser en priorité"
        + (f" ({detail})" if detail else "")
        + " : Screw, revue obligatoire ou score au-dessus du seuil. "
        + NOT_CONFORMITY
    )
    if flagged:
        out.recommend(
            "Ouvrir « Historique & révisions » et réviser en priorité les inspections marquées « Prioritaire »."
        )
    if any(r.get("product") == "screw" for r in business):
        out.recommend(SCREW_REVIEW)
    if hidden:
        out.add(f"{hidden} inspections de fixtures QA sont exclues.")


def rate(value):
    if isinstance(value, dict) and number(value.get("value")):
        return f"{value['value'] * 100:.1f} %".replace(".", ",")
    return "—"


def kpis_section(out, rows, named):
    rows = [r for r in rows if isinstance(r, dict) and not is_qa(r.get("product"))] if isinstance(rows, list) else []
    if named:
        rows = [r for r in rows if r.get("product") in named]
    if not rows:
        out.add("Aucun indicateur qualité disponible pour ce périmètre.")
        return
    table(
        out,
        "Indicateurs qualité (MS05)",
        ["Produit", "Inspections", "Au-dessus du seuil", "Couverture des révisions", "En attente", "Latence P95 (ms)"],
        [
            [
                name(r["product"]),
                (r.get("kpis") or {}).get("inspections", "—"),
                rate((r.get("kpis") or {}).get("model_flagged_rate")),
                rate((r.get("kpis") or {}).get("review_coverage")),
                (r.get("kpis") or {}).get("pending_review", "—"),
                fr(((r.get("kpis") or {}).get("inference_ms") or {}).get("p95"), 0)
                if number(((r.get("kpis") or {}).get("inference_ms") or {}).get("p95"))
                else "—",
            ]
            for r in rows
        ],
    )
    out.add(
        f"Indicateurs de {len(rows)} produit{'s' if len(rows) > 1 else ''}. « Au-dessus du seuil » est un signal du modèle, jamais un défaut confirmé. "
        + NOT_CONFORMITY
    )


def datasets_section(out, rows):
    rows = [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []
    if not rows:
        out.add("Le catalogue ne contient aucun jeu de données.")
        return
    table(
        out,
        "Jeux de données (MS03)",
        ["Jeu", "Produit", "Licence", "Rapports"],
        [
            [
                r.get("dataset_id", r.get("id", "—")),
                r.get("product_category", "—"),
                r.get("license", "—"),
                ", ".join(k for k, v in (r.get("reports") or {}).items() if v) or "—",
            ]
            for r in rows
        ],
    )
    out.add(
        f"{len(rows)} jeu{'x' if len(rows) > 1 else ''} de données référencé{'s' if len(rows) > 1 else ''} par MS03."
    )


def forecast_section(out, data):
    if isinstance(data, dict) and data.get("status") == "insufficient_data":
        out.paragraphs.append(
            "Prévision qualité : données insuffisantes. MS05 s’abstient plutôt que d’afficher une valeur peu fiable."
        )
    elif isinstance(data, dict) and number(data.get("prediction")):
        out.add(f"Prévision expérimentale du taux de défauts : {fr(data['prediction'] * 100, 1)} % (non qualifiée).")


def vision_section(out, rows, named):
    rows = [r for r in rows if isinstance(r, dict) and not is_qa(r.get("product"))] if isinstance(rows, list) else []
    if named:
        rows = [r for r in rows if r.get("product") in named]
    table(
        out,
        "Modèles de vision disponibles (MS02)",
        ["Produit", "Modèle", "Version du registre", "Qualification", "Seuil image"],
        [
            [
                name(r["product"]),
                r.get("model", "—"),
                r.get("registry_version", "—"),
                QUALIFICATION.get(r.get("qualification"), r.get("qualification", "—")),
                fr(r["image_threshold"]) if number(r.get("image_threshold")) else "—",
            ]
            for r in rows
        ],
    )
    if rows:
        out.add(
            f"{len(rows)} modèle{'s' if len(rows) > 1 else ''} de vision disponible{'s' if len(rows) > 1 else ''} pour l’inférence."
        )


# ---- image -----------------------------------------------------------------------------------------------------------------------------


def specialist_section(out, data):
    if not isinstance(data, dict) or not number(data.get("raw_score")) or not number(data.get("image_threshold")):
        return
    score, threshold = data["raw_score"], data["image_threshold"]
    above = score > threshold
    code = data.get("product")
    restricted = code == "screw" or data.get("decision") == "human_review_required"
    table(
        out,
        "Résultat du modèle spécialisé (MS02)",
        ["Produit", "Modèle", "Score", "Seuil", "Relation", "Décision", "Qualification"],
        [
            [
                name(code),
                data.get("model", "—"),
                fr(score, 4),
                fr(threshold, 4),
                "au-dessus" if above else "sous ou égal",
                DECISION.get(data.get("decision"), data.get("decision", "—")),
                QUALIFICATION.get(data.get("qualification"), data.get("qualification", "—")),
            ]
        ],
    )
    sentence = (
        f"Le modèle spécialisé de {name(code)} donne un score de {fr(score, 4)} pour un seuil de {fr(threshold, 4)}, "
        + (
            "au-dessus du seuil : une anomalie est possible, à faire vérifier."
            if above
            else "sous le seuil : aucune anomalie n’est signalée, ce qui ne prouve pas la conformité."
        )
    )
    out.add(sentence)
    if restricted:
        out.add(
            f"{name(code)} est un modèle non qualifié : la décision reste une revue humaine, quel que soit le score."
        )
        out.recommend(SCREW_REVIEW)
    out.recommend(NOT_CONFORMITY)
