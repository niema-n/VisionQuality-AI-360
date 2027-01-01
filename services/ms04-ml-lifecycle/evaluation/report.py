"""Compare product-level test metrics and write the local scientific report."""

from collections import Counter
from statistics import mean

from common import read_json, sha256, write_json

PRODUCTS = {"bottle": "Bottle", "metal_nut": "Metal Nut", "screw": "Screw"}
MODELS = {"baseline": "k-NN", "patchcore": "PatchCore", "padim": "PaDiM"}
COLUMNS = ("auroc", "ap", "precision", "recall", "specificity", "f1", "balanced_accuracy", "fpr", "fnr")
PIXEL = ("pixel_auroc", "pixel_ap", "aupro", "dice", "iou")


def fmt(value, digits=3):
    return "ND" if value is None else f"{value:.{digits}f}"


def objectives(row):
    return row["auroc"], row["recall"], -row["fpr"], -row["p95_ms"]


def pareto(rows, cohort):
    values = {row["model"]: objectives(row["metrics"]["ranks"][cohort]) for row in rows}
    result = []
    for model, candidate in values.items():
        if not any(all(a >= b for a, b in zip(other, candidate, strict=True)) and other != candidate
                   for other in values.values()):
            result.append(model)
    return result


def table(headers, rows):
    lines = [headers, ["---"] * len(headers), *rows]
    return "\n".join("| " + " | ".join(map(str, cells)) + " |" for cells in lines)


def report(output, jobs, lock, origin):
    results = []
    for product, model, _, job in jobs:
        path = output / "runs" / product / model
        rows = read_json(path / "predictions.json")
        errors = {cohort: {kind: dict(Counter(
            row["defect_type"] for row in rows if (cohort == "official" or row["primary"])
            and row["alert"] != row["anomalous"] and row["anomalous"] == (kind == "fn")
        )) for kind in ("fp", "fn")} for cohort in ("official", "primary")}
        tracking = read_json(path / "mlflow.json")
        stages = {name: read_json(path / f"{name}-stage.json")["seconds"]
                  for name in ("predict", "metrics", "replay")}
        results.append({"product": product, "model": model, "metrics": read_json(path / "metrics.json"),
                        "l07_metrics": job["l07_metrics"], "l07_run_id": job["frozen_run"]["run_id"],
                        "gold": job["frozen_run"]["release"]["versions"]["gold"], "mlflow": tracking,
                        "errors": errors, "durations": stages,
                        "exposure": dict(Counter(row["demo_training_status"] for row in rows))})
    goals = lock["plan"]["targets"]
    headings = ("Produit", "Modèle", "AUROC", "AP", "Préc.", "Rappel", "Spéc.", "F1", "BalAcc", "FPR", "FNR",
                "TP/TN/FP/FN", "Pixel AUROC", "Pixel AP", "AUPRO", "Dice", "IoU", "P50 ms", "P95 ms", "Objectifs")
    lines = ["# L08 — Évaluation scientifique des candidats gelés", "",
             f"Protocole SHA-256 `{lock['protocol_sha256']}`.",
             f"Verrou SHA-256 `{sha256(output / 'scientific-lock.json')}`.",
             "ND signifie que la métrique est indéfinie ou non applicable. Le k-NN ne produit pas de carte spatiale.",
             "Le primaire Bottle exclut deux images exposées, présentes dans les résultats officiels.",
             "Le statut historique de Metal Nut et Screw reste `unknown`.",
             "Les objectifs ponctuels sont AUROC ≥ 0,90, rappel ≥ 0,90, FPR ≤ 0,10 et P95 ≤ 2 s.", ""]
    frontiers, macros = {}, {}
    for cohort in ("official", "primary"):
        cells, intervals = [], []
        for row in results:
            values = row["metrics"]["ranks"][cohort]
            counts = values["confusion"]
            checks = [values["auroc"] >= goals["auroc"], values["recall"] >= goals["recall"],
                      values["fpr"] <= goals["fpr"], values["p95_ms"] <= goals["p95_ms"]]
            row.setdefault("goals", {})[cohort] = dict(zip(("auroc", "recall", "fpr", "p95_ms"), checks, strict=True))
            name = [PRODUCTS[row["product"]], MODELS[row["model"]]]
            cells.append([*name, *(fmt(values[key]) for key in COLUMNS),
                          "/".join(str(counts[key]) for key in ("tp", "tn", "fp", "fn")),
                          *(fmt((values["pixel"] or {}).get(key)) for key in PIXEL), fmt(values["p50_ms"], 1),
                          fmt(values["p95_ms"], 1), f"{sum(checks)}/4"])
            intervals.append([*name, sum(counts.values()), counts["tp"] + counts["fn"], counts["tn"] + counts["fp"],
                              *("–".join(fmt(bound) for bound in values["ci95"][key])
                                if values["ci95"][key] is not None else "ND"
                                for key in ("auroc", "ap", "precision", "recall", "specificity", "fpr", "fnr"))])
        lines.extend([f"## {('Cohorte officielle' if cohort == 'official' else 'Cohorte primaire')}", "",
                      table(headings, cells), "", "IC à 95 %", "",
                      table(("Produit", "Modèle", "n", "Anomalies", "Normales", "AUROC", "AP", "Précision",
                             "Rappel", "Spécificité", "FPR", "FNR"), intervals), ""])
        frontiers[cohort] = {product: pareto([row for row in results if row["product"] == product], cohort)
                             for product in PRODUCTS}
        metrics = (*COLUMNS, "p50_ms", "p95_ms")
        macros[cohort] = {}
        for model in MODELS:
            rows = [row["metrics"]["ranks"][cohort] for row in results if row["model"] == model]
            macros[cohort][model] = {key: mean(row[key] for row in rows) if all(row[key] is not None for row in rows)
                                     else None for key in metrics}
            macros[cohort][model].update(
                {key: mean(row["pixel"][key] for row in rows)
                 if all(row["pixel"] is not None and row["pixel"][key] is not None for row in rows)
                 else None for key in PIXEL}
            )
        lines.extend(["Moyennes macro à poids égal entre les trois produits, à partir des métriques par produit.", "",
                      table(("Modèle", *metrics, *PIXEL),
                            [[MODELS[model], *(fmt(value) for value in values.values())]
                             for model, values in macros[cohort].items()]), ""])
    lines.extend(["## Compromis et qualification prédictive", "",
                  "Le front de Pareto maximise AUROC et rappel, et minimise FPR et P95.",
                  "Les candidats ci-dessous sont des pistes à confirmer sur un jeu indépendant avant promotion.", ""])
    for product, name in PRODUCTS.items():
        official = ", ".join(MODELS[model] for model in frontiers["official"][product])
        primary = ", ".join(MODELS[model] for model in frontiers["primary"][product])
        candidates = [row for row in results if row["product"] == product]
        best_recall = max(candidates, key=lambda row: row["metrics"]["ranks"]["official"]["recall"])
        best_fpr = min(candidates, key=lambda row: row["metrics"]["ranks"]["official"]["fpr"])
        passed = ", ".join(MODELS[row["model"]] for row in candidates if all(row["goals"]["official"].values()))
        lines.append(f"- **{name}** — front officiel {official}, primaire {primary}. "
                     f"Rappel maximal {MODELS[best_recall['model']]}, FPR minimal {MODELS[best_fpr['model']]}. "
                     f"Quatre objectifs ponctuels sur l'officiel — {passed or 'aucun candidat'}.")
    lines.extend(["", "## Erreurs officielles, ressources et liens", "",
                  "RSS L08 mesure le processus d'inférence, L07 mesure le processus d'entraînement. "
                  "Les latences couvrent le prétraitement et l'inférence CPU après échauffement.",
                  "Les intervalles de classement respectent les groupes Gold et restent conditionnels à ces cohortes.",
                  "Les métriques pixel sont approchées par histogrammes fixes sur grille native. "
                  "Le détail de la borne AUROC par produit et cohorte figure dans chaque artefact metrics.json.", ""])
    rows = []
    for row in results:
        product, model, run = row["product"], row["model"], row["mlflow"]
        folder = f"runs/{product}/{model}"
        l07 = row["l07_metrics"]
        links = [f"[MLflow]({origin}/#/experiments/{run['experiment_id']}/runs/{run['run_id']})",
                 f"[courbes]({folder}/curves.png)", f"[métriques]({folder}/metrics.json)",
                 f"[exemples]({folder}/examples.json)"]
        errors = [" ".join(f"{kind}={count}" for kind, count in row["errors"]["official"][key].items()) or "0"
                  for key in ("fp", "fn")]
        rows.append([PRODUCTS[product], MODELS[model], *errors, fmt(l07["training_seconds"], 1),
                     fmt(l07["peak_rss_mib"], 0), fmt(row["metrics"]["inference"]["peak_rss_mib"], 0),
                     fmt(l07["model_bytes"] / 2**20, 2), " · ".join(links)])
    lines.append(table(("Produit", "Modèle", "FP", "FN par défaut", "Fit L07 (s)", "RSS L07 (Mio)", "RSS L08 (Mio)",
                        "Poids (Mio)", "Preuves"), rows))
    (output / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    write_json(output / "results.json", {"runs": results, "pareto": frontiers, "macro": macros})
