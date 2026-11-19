"""System 2 gate: structural checks, then SHACL on the candidate's delta (never the whole graph)."""

from __future__ import annotations

import re
from pathlib import Path

from pyshacl import validate
from rdflib import Graph, Literal
from rdflib.namespace import RDF

from .schema import O, Schema, ent_iri, literal_error, schema_graph, to_shacl


class Gate:
    def __init__(self, schema: Schema, conn, domain_dir: Path | None = None):
        self.schema, self.conn = schema, conn
        self.shapes = to_shacl(schema)
        extra = domain_dir / "shapes_extra.ttl" if domain_dir else None
        if extra and extra.exists():
            self.shapes.parse(extra, format="turtle")
        self.subclass = schema_graph(schema)
        self.shacl_calls = 0

    def _isa(self, cls: str, wanted: list[str]) -> bool:
        return any(w in self.schema.ancestors(cls) for w in wanted)

    def structural(self, subj_cls: str, pred: str, obj_cls: str | None, literal: str | None) -> list[str]:
        sc = self.schema
        if pred not in sc.predicates:
            return [f"unknown predicate {pred}"]
        d = sc.predicates[pred]
        errs = []
        if not self._isa(subj_cls, d.domains()):
            errs.append(f"domain: {subj_cls} not in {d.domains()} for {pred}")
        if sc.is_literal_range(pred):
            if literal is None:
                errs.append(f"{pred} needs a literal value")
            else:
                bad = [literal_error(r, literal) for r in d.ranges()]
                if all(bad):                # no type in the range accepts it (decision 105)
                    errs.append(f"{pred}: {bad[0]}")
                if d.enum and literal not in d.enum:
                    errs.append(f"{pred}: {literal!r} not in {d.enum}")
        else:
            if obj_cls is None:
                errs.append(f"{pred} needs an entity object")
            elif not self._isa(obj_cls, d.ranges()):
                errs.append(f"range: {obj_cls} not in {d.ranges()} for {pred}")
        return errs

    def shacl_delta(self, subj_id: str, subj_cls: str, pred: str, obj_id: str | None, obj_cls: str | None,
                    literal: str | None) -> list[str]:
        """Validate candidate + the subject's existing values of `pred` + type triples."""
        g = Graph()
        g += self.subclass
        s = ent_iri(subj_id)
        g.add((s, RDF.type, O[subj_cls]))
        if obj_id:
            g.add((ent_iri(obj_id), RDF.type, O[obj_cls]))
            g.add((s, O[pred], ent_iri(obj_id)))
        else:
            g.add((s, O[pred], Literal(literal)))
        for r in self.conn.execute(
            "SELECT a.object, a.object_is_entity, e.class FROM assertion a LEFT JOIN entity e ON e.id=a.object "
            "WHERE a.subject=? AND a.predicate=? AND a.status='accepted' AND a.retracted_at IS NULL",
            (subj_id, pred)).fetchall():
            if r["object_is_entity"]:
                g.add((ent_iri(r["object"]), RDF.type, O[r["class"]]))
                g.add((s, O[pred], ent_iri(r["object"])))
            else:
                g.add((s, O[pred], Literal(r["object"])))
        if obj_id and self.schema.predicates[pred].one_subject():   # other subjects of this object (decision 83)
            for r in self.conn.execute(
                "SELECT a.subject, e.class FROM assertion a JOIN entity e ON e.id=a.subject WHERE a.object=? "
                "AND a.object_is_entity AND a.predicate=? AND a.status='accepted' AND a.retracted_at IS NULL",
                (obj_id, pred)).fetchall():
                g.add((ent_iri(r["subject"]), RDF.type, O[r["class"]]))
                g.add((ent_iri(r["subject"]), O[pred], ent_iri(obj_id)))
        elif literal is not None and self.schema.predicates[pred].one_subject():   # a unique value (decision 105)
            for r in self.conn.execute(
                "SELECT a.subject, e.class FROM assertion a JOIN entity e ON e.id=a.subject WHERE a.object=? "
                "AND NOT a.object_is_entity AND a.predicate=? AND a.status='accepted' AND a.retracted_at IS NULL",
                (literal, pred)).fetchall():
                g.add((ent_iri(r["subject"]), RDF.type, O[r["class"]]))
                g.add((ent_iri(r["subject"]), O[pred], Literal(literal)))
        self.shacl_calls += 1
        conforms, _, text = validate(g, shacl_graph=self.shapes, inference="none", advanced=False)
        if conforms:
            return []
        msgs = re.findall(r"Message: (.*)", text) or re.findall(r"Constraint Violation[^\n]*", text)
        return [m.strip() for m in msgs][:3] or ["SHACL violation"]

    def completeness(self, completeness_shapes: Graph, data: Graph) -> tuple[bool, str]:
        conforms, _, text = validate(data, shacl_graph=completeness_shapes, inference="none")
        return conforms, text
