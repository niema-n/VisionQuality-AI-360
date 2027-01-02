"""Authorize a closed set of read-only business calls using delegated human JWTs."""

import hashlib
import json
import math
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

import httpx
from pydantic import ValidationError
from vq360_jwt_contract import Audience, InvalidAccessToken, PrincipalType

from .contracts import Fact, Problem, Product, Source, Strict
from .transport import fetch

AUDIENCE_SERVICES = {Audience.INSPECTIONS: "ms01", Audience.VISION: "ms02", Audience.DATASETS: "ms03",
                     Audience.MODELS: "ms04", Audience.QUALITY: "ms05"}


class InspectionArgs(Strict):
    inspection_id: UUID


class ProductArgs(Strict):
    product: Product


class FilterArgs(Strict):
    product: Product | None = None


@dataclass(frozen=True)
class Tool:
    audience: Audience
    permission: str
    path: str
    description: str
    args: type[Strict] = Strict
    fields: tuple[str, ...] = ()
    rooted_list: str | None = None
    rows: int = 12

    def schema(self, name):
        return {"type": "function", "function": {"name": name, "description": self.description,
                                                   "parameters": self.args.model_json_schema()}}


INSPECTION_FIELDS = ("id", "product", "source", "created_at", "verdict", "revision", "result")
MODEL_FIELDS = ("id", "product", "name", "algorithm", "version", "sha256", "status", "fixture")
VISION_FIELDS = ("product", "model", "model_version", "registry_name", "registry_version", "qualification",
                 "available", "image_threshold", "pixel_threshold", "l07_run_id", "gold_version")
TOOLS = {
    "inspections": Tool(Audience.INSPECTIONS, "inspections:read", "/v1/inspections",
                        "Liste les inspections récentes visibles par la personne", fields=INSPECTION_FIELDS, rows=40),
    "inspection": Tool(Audience.INSPECTIONS, "inspections:read", "/v1/inspections/{inspection_id}",
                       "Consulte une inspection précise avec son UUID", InspectionArgs, INSPECTION_FIELDS),
    "vision_models": Tool(Audience.VISION, "inspections:read", "/v1/models",
                          "Consulte les modèles de vision disponibles pour l'inférence", fields=VISION_FIELDS),
    "datasets": Tool(Audience.DATASETS, "datasets:read", "/api/v1/datasets",
                      "Liste les jeux de données du catalogue MS03", rooted_list="datasets"),
    "models": Tool(Audience.MODELS, "models:read", "/v1/models",
                   "Liste les versions de modèles du registre MS04", fields=MODEL_FIELDS, rows=40),
    "products": Tool(Audience.MODELS, "models:read", "/v1/products",
                     "Liste les produits enregistrés dans le catalogue", fields=("code", "name", "mode", "origin"),
                     rows=40),
    "kpis": Tool(Audience.QUALITY, "quality:read", "/v1/kpis",
                 "Consulte les indicateurs qualité et KPI, avec un produit facultatif", FilterArgs),
    "alerts": Tool(Audience.QUALITY, "quality:read", "/v1/alerts",
                   "Liste les alertes qualité, avec un produit facultatif", FilterArgs, rows=40),
    "forecast": Tool(Audience.QUALITY, "quality:read", "/v1/forecasts",
                      "Consulte la prévision qualité opérationnelle du produit demandé", ProductArgs),
}
IMAGE_TOOL = Tool(Audience.VISION, "inspections:create", "/v1/products/{product}/analyses",
                  "Inférence éphémère sur une image fournie", ProductArgs,
                  (*VISION_FIELDS, "raw_score", "above_threshold", "decision", "localization", "segmentation",
                   "geometry", "business_severity", "defect_type", "width", "height"))


class BusinessTools:
    def __init__(self, origins, verifiers, transport=fetch):
        self.origins = origins
        self.verifiers = verifiers
        self.transport = transport

    def delegate(self, subject, headers):
        grants = {}
        for audience, service in AUDIENCE_SERVICES.items():
            values = headers.getlist(f"x-{service}-authorization")
            if not values:
                continue
            if len(values) != 1 or not values[0].startswith("Bearer ") or len(values[0]) > 8192:
                raise Problem(401, "invalid_delegation")
            token = values[0][7:]
            try:
                principal = self.verifiers[audience].verify(token)
            except InvalidAccessToken:
                raise Problem(401, "invalid_delegation") from None
            if principal.kind != PrincipalType.USER or principal.subject != subject:
                raise Problem(403, "delegation_subject_mismatch")
            grants[audience] = (token, principal.permissions)
        return grants

    @staticmethod
    def allowed(tool, grants):
        return tool.audience in grants and tool.permission in grants[tool.audience][1]

    def schemas(self, grants):
        return [tool.schema(name) for name, tool in TOOLS.items() if self.allowed(tool, grants)]

    def plan(self, calls, grants):
        if not isinstance(calls, list) or len(calls) > 3:
            raise Problem(422, "tool_plan_rejected")
        result = []
        for call in calls:
            try:
                function = call["function"]
                name = function["name"]
                tool = TOOLS[name]
                if not self.allowed(tool, grants):
                    raise Problem(403, "tool_permission_required")
                arguments = function["arguments"]
                if isinstance(arguments, dict) and isinstance(arguments.get("product"), str):
                    arguments = {**arguments, "product": arguments["product"].strip().lower()}  # "Bottle" means bottle
                args = tool.args.model_validate(arguments).model_dump(mode="json", exclude_none=True)
            except (KeyError, TypeError, ValidationError):
                raise Problem(422, "tool_plan_rejected") from None
            result.append((name, tool, args))
        return result

    def read(self, name, tool, args, grants, *, image=None):
        if not self.allowed(tool, grants):
            raise Problem(403, "tool_permission_required")
        route = tool.path.format(**args)
        query = {key: value for key, value in args.items() if "{" + key + "}" not in tool.path}
        if name in {"inspections", "alerts"}:
            query["limit"] = 40
        if name == "forecast":
            query["source"] = "operational"
        headers = {"Authorization": "Bearer " + grants[tool.audience][0]}
        method = "GET"
        if image is not None and tool is IMAGE_TOOL:
            method = "POST"
            query["visuals"] = "false"
            headers["Content-Type"] = "image/png"
        elif image is not None or tool is IMAGE_TOOL:
            raise Problem(422, "tool_plan_rejected")
        try:
            data = self.transport(self.origins[tool.audience], route, method=method, query=query, headers=headers,
                                  content=image, seconds=20 if image else 5)
            if tool.rooted_list:
                data = data[tool.rooted_list]
            public = project(tool, data)
            encoded = json.dumps(public, ensure_ascii=False, allow_nan=False, sort_keys=True).encode()
            if len(encoded) > 96 * 1024:
                raise ValueError("Projected response exceeds the evidence budget")
        except httpx.HTTPStatusError as exc:
            status = exc.response.status_code
            if status in {401, 403, 404}:
                raise Problem(status, "source_access_denied" if status != 404 else "source_not_found") from None
            raise Problem(503, "source_unavailable") from None
        except (httpx.HTTPError, KeyError, ValueError, TypeError, RecursionError):
            raise Problem(503, "source_unavailable") from None
        selector = f"{route}?{httpx.QueryParams(query)}" if query else route
        source = Source(tool=name, service=AUDIENCE_SERVICES[tool.audience], route=selector,
                        retrieved_at=datetime.now(UTC).isoformat(), sha256=hashlib.sha256(encoded).hexdigest())
        return Fact(source=source, data=public)


COHORT_KEYS = ("auroc", "ap", "recall", "precision", "f1", "fpr", "p95_ms")


def finite(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def evidence_summary(evidence):
    """Registry evidence reduced to the figures a business answer needs; the raw evidence stays in the registry."""
    if not isinstance(evidence, dict):
        return None
    metrics = evidence.get("metrics") if isinstance(evidence.get("metrics"), dict) else {}
    cohorts = {}
    for cohort in ("official", "primary", "evaluation"):
        data = metrics.get(cohort)
        if isinstance(data, dict):
            cohorts[cohort] = {key: data[key] for key in COHORT_KEYS if finite(data.get(key))}
    goals = evidence.get("objectives") if isinstance(evidence.get("objectives"), dict) else {}
    summary = {"metrics": cohorts, "objectives": {key: value for key, value in goals.items() if finite(value)}}
    if isinstance(evidence.get("candidate"), bool):
        summary["candidate"] = evidence["candidate"]
    for key in ("scientific_qualification", "limitations"):
        if isinstance(evidence.get(key), str):
            summary[key] = evidence[key][:300]
    return summary


def project(tool, value):
    if isinstance(value, list):
        return [project(tool, row) for row in value[:tool.rows]]
    if not isinstance(value, dict):
        raise ValueError("Invalid source response")
    fields = {key: val for key, val in value.items() if not tool.fields or key in tool.fields}
    if tool.fields == MODEL_FIELDS:
        fields["summary"] = evidence_summary(value.get("evidence"))
    if tool.fields == INSPECTION_FIELDS and isinstance(fields.get("result"), dict):
        fields["result"] = project(IMAGE_TOOL, fields["result"])
    return fields
