"""Command line: `uv run oa <command>`. Run `uv run oa --help` for the list."""

from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path

from onboarding_agent.common import client_dirs, load_config, load_schema, path, read_csv_raw, read_json


def cmd_build_truth(args):
    from onboarding_agent.datagen.truth import build_truth
    c, o = build_truth(synthetic=args.synthetic)
    print(f"Clean pool saved to {path('truth_dir')}: {len(c)} customers, {len(o)} orders")


def cmd_make_clients(args):
    from onboarding_agent.datagen.messifier import make_all_clients
    from onboarding_agent.datagen.truth import load_truth
    out = path("clients_dir")
    if out.exists():
        shutil.rmtree(out)
    keys = make_all_clients(*load_truth(), out, load_config())
    for k in keys:
        names = [d["name"] for d in k["damages"] if d["level"] > 1]
        print(f"{k['client_id']}  {k['split']:4s}  L{k['level']}  {', '.join(names) or '(renames only)'}")
    print(f"\n{len(keys)} clients saved to {out}")


def cmd_profile(args):
    from onboarding_agent.profiler import profile_file, render
    p = profile_file(Path(args.file))
    print(json.dumps(p, indent=2, default=str) if args.json else render(p))


def cmd_validate(args):
    from onboarding_agent.validator import validate
    d = Path(args.folder)
    tables = {t: read_csv_raw(d / f"{t}.csv") for t in load_schema()["tables"] if (d / f"{t}.csv").exists()}
    acc = read_json(d / "accounting.json") if (d / "accounting.json").exists() else None
    print(validate(tables, load_schema(), acc).to_text())


def _clients(args):
    dirs = client_dirs(args.split)
    if args.clients:
        wanted = {f"client_{int(c):02d}" for c in args.clients.split(",")}
        dirs = [d for d in dirs if d.name in wanted]
    return dirs


def cmd_run(args):
    from onboarding_agent.systems import run_system
    root = run_system(args.system, _clients(args), backend=args.ai, workers=args.workers, resume=args.resume)
    print(f"{args.system}: outputs written to {root}")


def cmd_score(args):
    from onboarding_agent.scoring import score_system
    from onboarding_agent.systems import output_name
    name = output_name(args.system, args.ai)
    _, table = score_system(name, _clients(args))
    print(f"Scores for {name} ({args.split}); percentages:\n")
    print(table.to_string(index=False))
    print(f"\nSaved to {path('outputs_dir') / 'scores' / (name + '.md')}")


def cmd_onboard(args):
    from onboarding_agent.product import onboard
    onboard(Path(args.folder), args.client, backend=args.ai, auto_approve=args.yes)


def cmd_monthly(args):
    from onboarding_agent.product import monthly
    monthly(Path(args.folder), args.client, auto_approve=args.yes)


def cmd_next_month(args):
    from onboarding_agent.datagen.messifier import make_next_month
    from onboarding_agent.datagen.truth import load_truth
    for c in args.clients.split(","):
        cid = f"client_{int(c):02d}"
        out = path("clients_dir").parent / "next_month" / (cid + ("_drift" if args.drift else ""))
        make_next_month(*load_truth(), path("clients_dir") / cid, out, drift=args.drift)
        print(f"next month for {cid} -> {out}")


def main():
    ap = argparse.ArgumentParser(prog="oa", description="OnboardingAgent")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("build-truth", help="download the UCI data and build the clean pool")
    p.add_argument("--synthetic", action="store_true", help="use fully fake data instead")
    p.set_defaults(fn=cmd_build_truth)
    sub.add_parser("make-clients", help="make the 25 messy clients + answer keys").set_defaults(fn=cmd_make_clients)
    p = sub.add_parser("profile", help="summarise a messy CSV file")
    p.add_argument("file")
    p.add_argument("--json", action="store_true")
    p.set_defaults(fn=cmd_profile)
    p = sub.add_parser("validate", help="check a folder of cleaned CSVs against the schema")
    p.add_argument("folder")
    p.set_defaults(fn=cmd_validate)
    for name, fn, helptext in [("run", cmd_run, "run a system on the clients"), ("score", cmd_score, "score a system")]:
        p = sub.add_parser(name, help=helptext)
        p.add_argument("system", choices=["baseline", "oracle", "ai_one_shot", "agent"])
        p.add_argument("--split", default="dev", choices=["dev", "test", "all"])
        p.add_argument("--ai", default=None, choices=["gemini", "ollama", "mock"],
                       help="AI backend for ai_one_shot/agent (default: config.yaml)")
        p.add_argument("--clients", default="", help="only these clients, e.g. 1,8")
        p.add_argument("--workers", type=int, default=1, help="AI systems: clients processed at the same time")
        p.add_argument("--resume", action="store_true", help="AI systems: skip clients already finished")
        p.set_defaults(fn=fn)
    p = sub.add_parser("onboard", help="onboard a client's files: AI agent, your answers, approval, load")
    p.add_argument("folder", help="folder with customers.csv and orders.csv")
    p.add_argument("--client", required=True)
    p.add_argument("--ai", default=None, choices=["gemini", "ollama", "mock"])
    p.add_argument("--yes", action="store_true", help="approve automatically if the checks pass")
    p.set_defaults(fn=cmd_onboard)
    p = sub.add_parser("monthly", help="clean a new file from a known client with its saved recipe (no AI)")
    p.add_argument("folder")
    p.add_argument("--client", required=True)
    p.add_argument("--yes", action="store_true")
    p.set_defaults(fn=cmd_monthly)
    p = sub.add_parser("make-next-month", help="make next month's files for some clients (to test recipes)")
    p.add_argument("clients", help="e.g. 8,12")
    p.add_argument("--drift", action="store_true", help="the client also renamed a column")
    p.set_defaults(fn=cmd_next_month)
    args = ap.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
