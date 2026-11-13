"""`owler review ...` commands (registered from cli.py with one add_typer line)."""

from __future__ import annotations

import os
from pathlib import Path

import typer

from . import query, review

review_app = typer.Typer(help="Review proposals: list, show, accept, reject. Every decision records who and why.")


def _actor(by: str | None) -> str:
    return by or os.environ.get("OWLER_ACTOR") or os.environ.get("USER") or "cli"


def _run(fn, eng=None, dashboard_to=None):
    from . import cli
    if eng is not None and dashboard_to is not None:
        eng.after_write = cli.dashboard_hook(dashboard_to)    # review.* calls it only after a decision went through
    try:
        res = fn()
    except review.ReviewError as e:
        cli.fail(str(e))
    cli.emit(res)


DASH = typer.Option(None, "--dashboard", envvar="OWLER_DASHBOARD",
                    help="After the decision, refresh this dashboard page (env OWLER_DASHBOARD)")


@review_app.command("list")
def list_(kind: str = typer.Option(None), status: str = "pending", limit: int = 50):
    from . import cli
    cli.emit(query.proposals(cli.reader(), status, kind, limit))


@review_app.command("show")
def show(proposal_id: str):
    from . import cli
    _run(lambda: review.show(cli.reader(), proposal_id))


@review_app.command("accept")
def accept(proposal_id: str, note: str = typer.Option(None, help="Why"), by: str = typer.Option(None, help="Reviewer name"),
           dashboard_to: Path = DASH):
    from . import cli
    eng = cli.engine(decision=False)
    _run(lambda: review.accept(eng, proposal_id, _actor(by), note), eng, dashboard_to)


@review_app.command("reject")
def reject(proposal_id: str, note: str = typer.Option(None, help="Why"), by: str = typer.Option(None, help="Reviewer name"),
           dashboard_to: Path = DASH):
    from . import cli
    eng = cli.engine(decision=False)
    _run(lambda: review.reject(eng, proposal_id, _actor(by), note), eng, dashboard_to)


@review_app.command("reject-all")
def reject_all(kind: str = typer.Option(..., help="quarantine | merge | schema"),
               reason: str = typer.Option(None, help="Only reasons starting with this, e.g. low_support"),
               note: str = typer.Option(..., help="Why (required for bulk decisions)"),
               by: str = typer.Option(None), dashboard_to: Path = DASH):
    from . import cli
    eng = cli.engine(decision=False)
    _run(lambda: review.reject_where(eng, kind, reason, _actor(by), note), eng, dashboard_to)


@review_app.command("correct")
def correct(proposal_id: str,
            subject: str = typer.Option(None, help='Corrected subject, "Class:ref"'),
            predicate: str = typer.Option(None, help="Corrected predicate"),
            obj: str = typer.Option(None, "--object", help='Corrected object, "Class:ref" or a literal'),
            quote: str = typer.Option(None, help="Verbatim text from the same chunk that states the corrected fact"),
            note: str = typer.Option(..., help="Why (required)"),
            by: str = typer.Option(None, help="Reviewer name"), dashboard_to: Path = DASH):
    """Accept a refused candidate in corrected form; every check runs again on the corrected fact."""
    from . import cli
    eng = cli.engine(decision=False)
    _run(lambda: review.correct(eng, proposal_id, _actor(by), note, subject, predicate, obj, quote), eng, dashboard_to)


@review_app.command("relabel")
def relabel(ref: str, label: str, note: str = typer.Option(None, help="Why"), by: str = typer.Option(None),
            dashboard_to: Path = DASH):
    """Rename an entity (e.g. a diagram node ID) to a readable name; the old name stays as an alias."""
    from . import cli
    eng = cli.engine(decision=False)
    _run(lambda: review.relabel(eng, ref, label, _actor(by), note), eng, dashboard_to)
