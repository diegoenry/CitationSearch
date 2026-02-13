"""CLI for batch collection, download, export, and status."""

import argparse
import logging
import sys

import pandas as pd

from collectors import download_full_citations, refresh_all
from config import ALL_SOFTWARE, SOFTWARE_BY_NAME
from database import Database
from openalex_client import OpenAlexClient


def cmd_refresh(args):
    """Refresh aggregation data for software packages."""
    software_names = args.software if args.software else None
    refresh_all(software_names=software_names, force=args.force)


def cmd_download(args):
    """Download full citing works for deep dive analysis."""
    with OpenAlexClient() as client, Database() as db:
        for name in args.software:
            if name not in SOFTWARE_BY_NAME:
                print(f"Unknown software: {name}. Available: {list(SOFTWARE_BY_NAME.keys())}")
                continue
            count = download_full_citations(
                client, db, name, max_results=args.max_results
            )
            print(f"Downloaded {count} citing works for {name}")


def cmd_export(args):
    """Export comparison data to CSV or Excel."""
    with Database() as db:
        # Gather summary data
        papers_df = db.get_software_papers()
        if papers_df.empty:
            print("No data found. Run 'python cli.py refresh' first.")
            return

        # Build summary per software
        summary = papers_df.groupby("software_name").agg(
            group=("software_group", "first"),
            papers=("openalex_id", "count"),
            total_citations=("total_citations", "sum"),
            earliest_paper=("paper_year", "min"),
        ).reset_index()

        output = args.output
        fmt = args.format

        if fmt == "csv":
            summary.to_csv(output, index=False)
        elif fmt == "xlsx":
            with pd.ExcelWriter(output, engine="openpyxl") as writer:
                summary.to_excel(writer, sheet_name="Summary", index=False)
                papers_df.to_excel(writer, sheet_name="Papers", index=False)

                # Add cache status
                cache_df = db.cache_status()
                if not cache_df.empty:
                    cache_df.to_excel(writer, sheet_name="Cache Status", index=False)

                # Add download status
                dl_df = db.download_status()
                if not dl_df.empty:
                    dl_df.to_excel(writer, sheet_name="Downloads", index=False)

        print(f"Exported to {output}")


def cmd_import_jif(args):
    """Import JCR Impact Factor data from a CSV file."""
    csv_path = args.csv_file
    with Database() as db:
        if not db.has_source_data():
            print(
                "No source metadata in database. Run 'python cli.py refresh' first "
                "to collect journal metadata before importing JIF data."
            )
            return

        try:
            updated = db.import_jif_csv(csv_path)
            print(f"Updated {updated} sources with JCR Impact Factor data from {csv_path}")
        except FileNotFoundError:
            print(f"File not found: {csv_path}")
        except ValueError as e:
            print(f"CSV format error: {e}")
        except Exception as e:
            print(f"Import failed: {e}")


def cmd_status(args):
    """Show current cache and download status."""
    with Database() as db:
        papers_df = db.get_software_papers()
        if papers_df.empty:
            print("No data found. Run 'python cli.py refresh' first.")
            return

        print("\n=== Software Papers ===")
        summary = papers_df.groupby("software_name").agg(
            group=("software_group", "first"),
            papers=("openalex_id", "count"),
            total_citations=("total_citations", "sum"),
        ).reset_index()
        print(summary.to_string(index=False))

        print("\n=== Cache Status ===")
        cache_df = db.cache_status()
        if cache_df.empty:
            print("No cached aggregation data.")
        else:
            print(cache_df.to_string(index=False))

        print("\n=== Full Downloads ===")
        dl_df = db.download_status()
        if dl_df.empty:
            print("No full citation downloads yet.")
        else:
            print(dl_df.to_string(index=False))


def main():
    parser = argparse.ArgumentParser(
        description="R24 WebSearch v4: OpenAlex Citation Analysis Tool"
    )
    subparsers = parser.add_subparsers(dest="command", help="Available commands")

    # refresh
    p_refresh = subparsers.add_parser("refresh", help="Refresh aggregation data")
    p_refresh.add_argument(
        "--software", nargs="+",
        help="Software names to refresh (default: all)",
    )
    p_refresh.add_argument(
        "--force", action="store_true",
        help="Force refresh even if cache is valid",
    )

    # download
    p_download = subparsers.add_parser("download", help="Download full citing works")
    p_download.add_argument(
        "--software", nargs="+", required=True,
        help="Software names to download citations for",
    )
    p_download.add_argument(
        "--max-results", type=int, default=None,
        help="Maximum number of works to download",
    )

    # export
    p_export = subparsers.add_parser("export", help="Export data to CSV/Excel")
    p_export.add_argument(
        "--format", choices=["csv", "xlsx"], default="xlsx",
        help="Output format (default: xlsx)",
    )
    p_export.add_argument(
        "--output", default="citations_report.xlsx",
        help="Output file path",
    )

    # status
    subparsers.add_parser("status", help="Show cache and download status")

    # import-jif
    p_jif = subparsers.add_parser(
        "import-jif",
        help="Import JCR Impact Factor data from a CSV file",
    )
    p_jif.add_argument(
        "csv_file",
        help="Path to CSV with columns: issn (or journal_name) + impact_factor",
    )

    args = parser.parse_args()
    if args.command is None:
        parser.print_help()
        sys.exit(1)

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
    )

    commands = {
        "refresh": cmd_refresh,
        "download": cmd_download,
        "export": cmd_export,
        "status": cmd_status,
        "import-jif": cmd_import_jif,
    }
    commands[args.command](args)


if __name__ == "__main__":
    main()
