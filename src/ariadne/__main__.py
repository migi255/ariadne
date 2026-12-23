"""Configured startup/checks and read-only inspection/export of retained evidence."""

import argparse
import json
import sys

from .evidence import EvidenceStore


def main():
    if len(sys.argv) > 1 and sys.argv[1] in ("advise", "evidence"):
        from . import advice
        from datetime import datetime
        parser = argparse.ArgumentParser(description="Query-time advice from an exported knowledge package (advisory only).")
        parser.add_argument("command", choices=("advise", "evidence"))
        parser.add_argument("package", help="knowledge package JSON")
        parser.add_argument("target", help="advise: a SPARQL file, or - for stdin; evidence: a Finding id")
        parser.add_argument("--now", help="ISO time for the freshness check (default: the current time)")
        args = parser.parse_args()
        with open(args.package, encoding="utf-8") as handle:
            package = json.load(handle)
        if args.command == "evidence":
            entry = advice.evidence(package, args.target)
            print(json.dumps(entry, indent=2) if entry else f"No Finding {args.target} in this package")
            raise SystemExit(0 if entry else 1)
        with (open(args.target, encoding="utf-8") if args.target != "-" else sys.stdin) as handle:
            query = handle.read()
        print(json.dumps(advice.advise(package, query, now=datetime.fromisoformat(args.now) if args.now else None), indent=2))
        return
    if len(sys.argv) > 1 and sys.argv[1] == "documents":
        from . import documents
        parser = argparse.ArgumentParser(description="Trusted local document controls. Stop active runs before modifying support.")
        parser.add_argument("command", choices=("documents",))
        parser.add_argument("database")
        parser.add_argument("resource")
        parser.add_argument("action", choices=("retain", "release-retention", "review", "unreview", "dispute", "activate-skill", "deactivate", "supersede"))
        parser.add_argument("--operator", required=True, help="Audit label, not authenticated identity")
        parser.add_argument("--reason", required=True)
        parser.add_argument("--replacement", help="Registered successor ID for supersede")
        args = parser.parse_args()
        store = EvidenceStore(args.database)
        try:
            result = documents.manage(store, args.resource, action=args.action, operator=args.operator,
                                      reason=args.reason, replacement=args.replacement)
            print(result.model_dump_json(indent=2))
        finally:
            store.close()
        return
    if len(sys.argv) > 1 and sys.argv[1] in ("package", "lint"):
        from rdflib import Dataset, Graph
        from rdflib.util import guess_format
        from .ir import GraphScope, SourceView
        from .lint import lint
        from .package import dumps, knowledge_package
        from .sparql import LocalDatasetSource, LocalSource, parse_local
        parser = argparse.ArgumentParser(description="Knowledge package, or evidence-backed lint of one SPARQL query, "
                                                     "for one local source/view and its authorized scope, or (package "
                                                     "only) for a configured graph-scoped HTTP source. Nothing is "
                                                     "executed unless --recheck is given.")
        parser.add_argument("command", choices=("package", "lint"))
        parser.add_argument("database")
        parser.add_argument("data", nargs="?", help="Local RDF of the source, used to check freshness and authorization")
        parser.add_argument("--query", help="lint: SPARQL query file, or - for standard input")
        parser.add_argument("--source")
        parser.add_argument("--view")
        parser.add_argument("--graph", action="append", default=[], help="Authorized named graph (repeat); omit for one plain graph")
        parser.add_argument("--profile", help="package: TOML deployment profile of a graph-scoped HTTP source "
                                              "(source and graphs come from it; COUNT indicators are measured)")
        parser.add_argument("--recheck", action="store_true", help="package --profile: re-run the join witnesses of "
                                                                     "remote routes so they may become guidance-eligible")
        args = parser.parse_args()
        remote = args.profile is not None
        if (remote and (args.command != "package" or args.data or args.source or args.view or args.graph)
                or not remote and (args.recheck or not (args.data and args.source and args.view))):
            parser.error("give DATA --source --view [--graph ...], or (package only) --profile [--recheck]")
        try:
            if remote:
                from .deployment import load_config, make_source
                source = make_source(load_config(args.profile))
                if source.authorized_scope.mode != "named_set":
                    raise ValueError("the profile configures no source.graphs")
            else:
                view, data = SourceView(source=args.source, view=args.view), Dataset() if args.graph else Graph()
                parse_local(data, args.data, guess_format(args.data))
                source = (LocalDatasetSource(view, data, GraphScope(mode="named_set", graphs=tuple(sorted(set(args.graph)))))
                          if args.graph else LocalSource(view, data))
            # Only a recheck writes (its receipts); otherwise the store is opened read-only and never migrated.
            store = EvidenceStore(args.database, read_only=not args.recheck)
        except Exception as error:  # rdflib parse errors have no common base class.
            print(f"{args.command.capitalize()} failed: source, scope or store unavailable ({type(error).__name__})", file=sys.stderr)
            raise SystemExit(1) from None
        try:
            if args.command == "lint":
                if not args.query:
                    raise ValueError("lint needs --query FILE or --query -")
                with (open(args.query, encoding="utf-8") if args.query != "-" else sys.stdin) as handle:
                    print(dumps(lint(handle.read(), store, source)), end="")
            else:
                print(dumps(knowledge_package(store, source, recheck=args.recheck)), end="")
        except (ValueError, OSError) as error:
            print(f"{args.command.capitalize()} failed: {error}", file=sys.stderr)
            raise SystemExit(1) from None
        finally:
            store.close()
        return
    if len(sys.argv) > 1 and sys.argv[1] in ("serve", "check"):
        from .deployment import ConfigError, preflight, serve
        parser = argparse.ArgumentParser(description="Configured Ariadne deployment")
        parser.add_argument("command", choices=("serve", "check"))
        parser.add_argument("--profile", required=True, help="TOML path or name in ./profiles")
        args = parser.parse_args()
        try:
            if args.command == "serve":
                serve(args.profile)
            else:
                result = preflight(args.profile)
                print(json.dumps(result, indent=2))
                if not result["ok"]:
                    raise SystemExit(1)
        except (ConfigError, OSError) as error:
            print("Startup failed: " + str(error) if isinstance(error, ConfigError) else "Startup failed: filesystem or UI listener unavailable", file=sys.stderr)
            raise SystemExit(1) from None
        return
    parser = argparse.ArgumentParser(description=__doc__, epilog="Deployment: ariadne check|serve --profile NAME (TOML file or named profile). "
                                     "Knowledge package / lint: ariadne package|lint DATABASE DATA --source ID --view NAME [--graph IRI ...] [--query FILE]; "
                                     "remote package: ariadne package DATABASE --profile NAME [--recheck].")
    parser.add_argument("command", choices=("inspect", "export", "notes"))
    parser.add_argument("database")
    parser.add_argument("receipt")
    args = parser.parse_args()
    store = EvidenceStore(args.database, read_only=True)
    try:
        if args.command == "notes":
            print(store.notes(args.receipt), end="")
        elif args.command == "export":
            print(store.export(args.receipt), end="")
        else:
            print(json.dumps(store.inspect(args.receipt), ensure_ascii=False, indent=2))
    finally:
        store.close()


if __name__ == "__main__":
    main()
