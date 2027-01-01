"""Generate the five VisionQuality AI 360 Grafana dashboards (L16.1) from compact panel definitions.

Every expression uses only metrics declared in observability/metrics-contract.json (checked by check_contract.py).
Run: python observability/grafana/build_dashboards.py  -> observability/grafana/dashboards/*.json
"""
# ruff: noqa: E501
from __future__ import annotations

import json
from pathlib import Path

OUT = Path(__file__).parent / "dashboards"
DS = {"type": "prometheus", "uid": "vq360-prometheus"}
ORIGIN = 'data_origin=~"$data_origin"'


def target(expr: str, legend: str = "", ref: str = "A") -> dict:
    return {"datasource": DS, "expr": expr, "legendFormat": legend, "refId": ref}


def panel(title, kind, exprs, x, y, w=8, h=7, unit="short", desc=""):
    """kind: timeseries | stat | table. exprs: list of (expr, legend)."""
    p = {
        "type": kind, "title": title, "description": desc, "datasource": DS,
        "gridPos": {"x": x, "y": y, "w": w, "h": h},
        "fieldConfig": {"defaults": {"unit": unit}, "overrides": []},
        "targets": [target(e, lg, chr(65 + i)) for i, (e, lg) in enumerate(exprs)],
    }
    if kind == "stat":
        p["options"] = {"reduceOptions": {"calcs": ["lastNotNull"]}, "colorMode": "value"}
    return p


def row(title, y):
    return {"type": "row", "title": title, "gridPos": {"x": 0, "y": y, "w": 24, "h": 1}, "collapsed": False}


def dashboard(uid, title, panels, origin_var=False, tags=()):
    # assign ids and lay panels out; each entry is already positioned by the caller
    for i, p in enumerate(panels, 1):
        p["id"] = i
    variables = []
    if origin_var:
        variables.append({
            "name": "data_origin", "label": "Origine des données", "type": "custom", "multi": True, "includeAll": True,
            "allValue": ".*", "current": {"text": "All", "value": "$__all"},
            "query": "production,simulation,qualification,physical_unverified", "datasource": DS,
        })
    return {
        "uid": uid, "title": title, "schemaVersion": 39, "version": 1, "editable": False, "timezone": "browser",
        "refresh": "30s", "time": {"from": "now-1h", "to": "now"}, "tags": ["vq360", *tags], "panels": panels,
        "templating": {"list": variables}, "annotations": {"list": []},
        "description": "Généré par observability/grafana/build_dashboards.py. Aucune valeur n'est une décision de conformité pièce.",
    }


def infrastructure():
    c = 'name=~"vq360.*"'
    return dashboard("vq360-infra", "VQ360 - Infrastructure", [
        row("Disponibilité", 0),
        panel("Cibles en ligne", "stat", [('sum(up{job="vq360"})', "up")], 0, 1, 6, 5),
        panel("Cibles hors ligne", "stat", [('count(up{job="vq360"} == 0) or vector(0)', "down")], 6, 1, 6, 5),
        panel("État des cibles", "table", [('up{job="vq360"}', "")], 12, 1, 12, 5),
        row("Conteneurs (cAdvisor)", 6),
        panel("Mémoire (working set)", "timeseries", [(f"container_memory_working_set_bytes{{{c}}}", "{{name}}")], 0, 7, 12, 8, "bytes"),
        panel("CPU", "timeseries", [(f"rate(container_cpu_usage_seconds_total{{{c}}}[1m])", "{{name}}")], 12, 7, 12, 8, "percentunit"),
        panel("Mémoire / limite", "timeseries", [(f"container_memory_working_set_bytes{{{c}}} / (container_spec_memory_limit_bytes{{{c}}} > 0)", "{{name}}")], 0, 15, 12, 7, "percentunit"),
        panel("Redémarrages (15 min)", "timeseries", [(f"changes(container_start_time_seconds{{{c}}}[15m])", "{{name}}")], 12, 15, 12, 7),
        row("Processus applicatifs", 22),
        panel("Mémoire résidente par service", "timeseries", [("vq360_process_resident_memory_bytes", "{{service}}")], 0, 23, 8, 7, "bytes"),
        panel("CPU par service", "timeseries", [("rate(vq360_process_cpu_seconds_total[1m])", "{{service}}")], 8, 23, 8, 7, "percentunit"),
        panel("Descripteurs de fichiers", "timeseries", [("vq360_process_open_fds", "{{service}}")], 16, 23, 8, 7),
    ], tags=("infrastructure",))


def microservices():
    return dashboard("vq360-services", "VQ360 - Microservices", [
        row("Trafic HTTP", 0),
        panel("Requêtes / s par service", "timeseries", [("sum by (service) (rate(vq360_http_requests_total[1m]))", "{{service}}")], 0, 1, 8, 8, "reqps"),
        panel("Taux d'erreurs 5xx", "timeseries", [('sum by (service) (rate(vq360_http_requests_total{status=~"5.."}[5m])) / sum by (service) (rate(vq360_http_requests_total[5m]))', "{{service}}")], 8, 1, 8, 8, "percentunit"),
        panel("Requêtes en cours", "timeseries", [("vq360_http_requests_in_flight", "{{service}}")], 16, 1, 8, 8),
        row("Latence", 9),
        panel("p50", "timeseries", [("histogram_quantile(0.5, sum by (service, le) (rate(vq360_http_request_duration_seconds_bucket[5m])))", "{{service}}")], 0, 10, 8, 8, "s"),
        panel("p95", "timeseries", [("histogram_quantile(0.95, sum by (service, le) (rate(vq360_http_request_duration_seconds_bucket[5m])))", "{{service}}")], 8, 10, 8, 8, "s"),
        panel("p99", "timeseries", [("histogram_quantile(0.99, sum by (service, le) (rate(vq360_http_request_duration_seconds_bucket[5m])))", "{{service}}")], 16, 10, 8, 8, "s"),
        row("Détail", 18),
        panel("Codes de statut", "timeseries", [("sum by (service, status) (rate(vq360_http_requests_total[5m]))", "{{service}} {{status}}")], 0, 19, 12, 8, "reqps"),
        panel("Routes les plus lentes (p95)", "table", [("topk(10, histogram_quantile(0.95, sum by (service, route, le) (rate(vq360_http_request_duration_seconds_bucket[15m]))))", "")], 12, 19, 12, 8),
        panel("WebSockets actifs", "timeseries", [("sum by (service, route) (vq360_websocket_connections_active)", "{{service}} {{route}}")], 0, 27, 12, 7),
        panel("Versions déployées", "table", [("vq360_build_info", "")], 12, 27, 12, 7),
    ], tags=("services",))


def vision():
    return dashboard("vq360-vision", "VQ360 - Computer Vision / IA", [
        row("Inspections et analyses (une décision n'est jamais une conformité qualifiée)", 0),
        panel("Inspections MS01 / s", "timeseries", [(f"sum by (product, decision) (rate(vq360_inspections_total{{{ORIGIN}}}[5m]))", "{{product}} {{decision}}")], 0, 1, 8, 8, "reqps"),
        panel("Analyses MS02 / s", "timeseries", [("sum by (product, decision) (rate(vq360_vision_analyses_total[5m]))", "{{product}} {{decision}}")], 8, 1, 8, 8, "reqps"),
        panel("Détections YOLO par classe", "timeseries", [("sum by (label) (rate(vq360_vision_detections_total[5m]))", "{{label}}")], 16, 1, 8, 8),
        row("Inférence", 9),
        panel("Latence d'inférence p95 par produit", "timeseries", [("histogram_quantile(0.95, sum by (product, le) (rate(vq360_vision_inference_seconds_bucket[10m])))", "{{product}}")], 0, 10, 8, 8, "s"),
        panel("Modèles prêts (MS02)", "stat", [("max(vq360_vision_models_ready)", "")], 8, 10, 4, 8),
        panel("Erreurs de vision par code", "timeseries", [("sum by (code) (increase(vq360_vision_errors_total[10m]))", "{{code}}")], 12, 10, 12, 8),
        row("Vidéo (simulation séparée du physique non vérifié)", 18),
        panel("Images traitées / abandonnées", "timeseries", [("sum(rate(vq360_video_frames_processed_total[1m]))", "traitées"), ("sum(rate(vq360_video_frames_dropped_total[1m]))", "abandonnées")], 0, 19, 8, 8),
        panel("Pistes confirmées", "timeseries", [("sum(rate(vq360_video_tracks_confirmed_total[5m]))", "pistes")], 8, 19, 8, 8),
        panel("Sessions par origine", "timeseries", [(f"sum by (data_origin, end_reason) (increase(vq360_video_sessions_total{{{ORIGIN}}}[15m]))", "{{data_origin}} {{end_reason}}")], 16, 19, 8, 8),
        panel("Abstentions par motif", "timeseries", [(f"sum by (data_origin, reason) (increase(vq360_video_abstentions_total{{{ORIGIN}}}[15m]))", "{{data_origin}} {{reason}}")], 0, 27, 12, 8),
        panel("Revues humaines MS01", "timeseries", [("sum by (verdict) (increase(vq360_reviews_total[1h]))", "{{verdict}}")], 12, 27, 12, 8),
    ], origin_var=True, tags=("vision",))


def mlops():
    return dashboard("vq360-mlops", "VQ360 - Data Engineering / MLOps", [
        row("Catalogue de données (MS03)", 0),
        panel("Catalogue joignable", "stat", [("min(vq360_data_catalogue_up)", "")], 0, 1, 4, 6),
        panel("Jeux de données / versions", "stat", [("max(vq360_data_datasets_recorded)", "jeux"), ("max(vq360_data_versions_recorded)", "versions")], 4, 1, 6, 6),
        panel("Opérations de publication", "timeseries", [("sum by (state) (vq360_data_operations_recorded)", "{{state}}")], 10, 1, 14, 6),
        row("Registre et suivi des modèles (MS04)", 7),
        panel("MLflow joignable", "stat", [("min(vq360_model_tracking_up)", "")], 0, 8, 4, 6),
        panel("Versions de modèles", "timeseries", [("sum by (status, nature) (vq360_model_versions_recorded)", "{{status}} {{nature}}")], 4, 8, 10, 6),
        panel("Déploiements enregistrés", "timeseries", [("sum by (environment, kind) (vq360_model_deployments_total)", "{{environment}} {{kind}}")], 14, 8, 10, 6),
        row("Qualité prédictive et dérive (MS05) - production seule, jamais mélangée à la simulation", 14),
        panel("Dernier cycle réussi (âge)", "stat", [("time() - max(vq360_quality_last_successful_run_timestamp_seconds)", "")], 0, 15, 6, 6, "s"),
        panel("Sources MS05", "table", [("vq360_quality_source_up", "")], 6, 15, 6, 6),
        panel("Alertes qualité ouvertes", "timeseries", [("sum by (kind, severity) (vq360_quality_alerts_open)", "{{kind}} {{severity}}")], 12, 15, 12, 6),
        panel("Dérive détectée", "timeseries", [(f"max by (product, family, data_origin) (vq360_quality_drift_detected{{{ORIGIN}}})", "{{product}} {{family}} {{data_origin}}")], 0, 21, 12, 7),
        panel("Part de colonnes en dérive", "timeseries", [(f"max by (product, family, data_origin) (vq360_quality_drift_share{{{ORIGIN}}})", "{{product}} {{family}} {{data_origin}}")], 12, 21, 12, 7, "percentunit"),
        panel("Enregistrements par origine", "timeseries", [(f"sum by (product, data_origin) (vq360_quality_records{{{ORIGIN}}})", "{{product}} {{data_origin}}")], 0, 28, 12, 7),
        panel("Rapports prédictifs (expérimentaux)", "timeseries", [("sum by (status) (vq360_quality_predictive_reports_recorded)", "{{status}}")], 12, 28, 12, 7),
        panel("Couverture des labels humains", "timeseries", [(f"max by (product, data_origin) (vq360_quality_label_coverage_ratio{{{ORIGIN}}})", "{{product}} {{data_origin}}")], 0, 35, 12, 7, "percentunit",
              "Part des faits portant un label définitif. Les labels de qualification ne sont pas des revues humaines."),
        panel("États de labellisation", "timeseries", [(f"sum by (product, state, data_origin) (vq360_quality_labelled_records{{{ORIGIN}}})", "{{product}} {{state}} {{data_origin}}")], 12, 35, 12, 7, "short",
              "reviewed / pending / unresolved ; abstained compte tous les cas renvoyés à l'humain."),
        panel("Matrice de confusion (décisions du modèle contre labels)", "timeseries", [(f"sum by (product, cell, data_origin) (vq360_quality_confusion_records{{{ORIGIN}}})", "{{product}} {{cell}} {{data_origin}}")], 0, 42, 12, 7, "short",
              "Les abstentions sont des cellules séparées, jamais des prédictions."),
        panel("Précision, rappel, FPR, exactitude (cas décidés et labellisés)", "timeseries", [(f"max by (product, metric, data_origin) (vq360_quality_performance_ratio{{{ORIGIN}}})", "{{product}} {{metric}} {{data_origin}}")], 12, 42, 12, 7, "percentunit",
              "Absent tant qu'aucun cas décidé n'est labellisé. Aucun seuil de modèle n'est modifié."),
    ], origin_var=True, tags=("mlops",))


def security():
    return dashboard("vq360-security", "VQ360 - Sécurité", [
        row("Authentification (MS07) - évènements d'audit cumulés, sans identité d'utilisateur", 0),
        panel("Connexions réussies / échouées (5 min)", "timeseries", [('increase(vq360_auth_audit_events_total{event="login_succeeded"}[5m])', "réussies"), ('increase(vq360_auth_audit_events_total{event="login_failed"}[5m])', "échouées")], 0, 1, 8, 8),
        panel("Réutilisation de jeton de rafraîchissement", "stat", [('sum(increase(vq360_auth_audit_events_total{event="refresh_reuse_detected"}[24h]))', "24 h")], 8, 1, 4, 8),
        panel("Refus 429 (limitation de débit, 10 min)", "timeseries", [('sum(increase(vq360_auth_errors_total{code="rate_limited"}[10m]))', "refus")], 12, 1, 12, 8),
        row("Refus HTTP", 9),
        panel("401 par service", "timeseries", [('sum by (service) (rate(vq360_http_requests_total{status="401"}[5m]))', "{{service}}")], 0, 10, 8, 8, "reqps"),
        panel("403 par service", "timeseries", [('sum by (service) (rate(vq360_http_requests_total{status="403"}[5m]))', "{{service}}")], 8, 10, 8, 8, "reqps"),
        panel("Erreurs d'authentification MS07 par code", "timeseries", [("sum by (code) (increase(vq360_auth_errors_total[10m]))", "{{code}}")], 16, 10, 8, 8),
        row("Contrôle de /metrics et de l'observabilité", 18),
        panel("Accès refusés à /metrics", "timeseries", [("sum by (service) (increase(vq360_metrics_auth_failures_total[10m]))", "{{service}}")], 0, 19, 8, 7),
        panel("Collecteurs en erreur", "timeseries", [("sum by (service) (increase(vq360_metrics_collect_errors_total[10m]))", "{{service}}")], 8, 19, 8, 7),
        panel("Débordement de cardinalité", "timeseries", [("sum by (service) (increase(vq360_metrics_series_overflow_total[1h]))", "{{service}}")], 16, 19, 8, 7),
        panel("Alertes actives", "table", [('ALERTS{alertstate="firing"}', "")], 0, 26, 24, 7),
    ], tags=("security",))


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for build in (infrastructure, microservices, vision, mlops, security):
        d = build()
        (OUT / f"{d['uid']}.json").write_text(json.dumps(d, indent=1, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
        print(d["uid"], len([p for p in d["panels"] if p["type"] != "row"]), "panels")


if __name__ == "__main__":
    main()
