"""main.py - the one command to run everything.

    python main.py                 -> opens the dashboard (default)
    python main.py dashboard       -> same
    python main.py init-db         -> creates the database
    python main.py run --job 3     -> runs/resumes job 3 (the dashboard does this for you)
    python main.py quick ...       -> create + run a job from the command line
    python main.py mock-site       -> serves a fake add-place page for testing
"""

import argparse        # reads the words you type after "python main.py"
import functools
import http.server     # a tiny built-in web server (used for the mock site)
import subprocess
import sys             # sys.executable = the Python that is running us
from pathlib import Path

import config
from database.database import Database


def cmd_dashboard(_args):
    app = Path(__file__).parent / "dashboard" / "app.py"
    # Start Streamlit using the same Python that runs this file.
    subprocess.run([sys.executable, "-m", "streamlit", "run", str(app)])


def cmd_init_db(_args):
    Database()                                      # creating the object creates the tables
    print(f"Database ready at {config.DB_PATH}")


def cmd_run(args):
    from pipeline import run_job                    # imported here so 'dashboard' starts faster
    run_job(args.job)


def cmd_quick(args):
    from pipeline import run_job
    db = Database()
    job_id = db.create_job(args.location, args.categories, args.max, args.radius, args.mode)
    print(f"Created job {job_id}")
    run_job(job_id)
    job = db.get_job(job_id)
    summary = {k: job[k] for k in ("status", "discovered", "submitted", "duplicates", "failed", "rejected")}
    usage = db.google_api_usage_summary(
        job_id, config.GOOGLE_DAILY_REQUEST_LIMIT, config.GOOGLE_MONTHLY_REQUEST_LIMIT
    )
    summary["google_api_requests"] = usage["job_count"]
    summary["requests_last_24h"] = f"{usage['daily_count']}/{usage['daily_limit']}"
    summary["requests_last_31_days"] = f"{usage['monthly_count']}/{usage['monthly_limit']}"
    print(summary)


def cmd_mock_site(args):
    folder = Path(__file__).parent / "tests" / "mock_site"
    log_file = folder / "received.jsonl"              # every submitted form is saved here

    class Handler(http.server.SimpleHTTPRequestHandler):
        def do_POST(self):                            # the mock page POSTs the form here
            body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
            with open(log_file, "ab") as out:
                out.write(body.replace(b"\r\n", b" | ").replace(b"\n", b" ") + b"\n")
            self.send_response(204)
            self.end_headers()

        def log_message(self, *a):                    # keep the terminal quiet
            pass

    handler = functools.partial(Handler, directory=str(folder))
    print(f"Mock site on http://localhost:{args.port}/add-place/  (Ctrl+C to stop)")
    http.server.ThreadingHTTPServer(("127.0.0.1", args.port), handler).serve_forever()


def main():
    parser = argparse.ArgumentParser(description="Standalone Google Maps scraper + form automation")
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("dashboard").set_defaults(func=cmd_dashboard)
    sub.add_parser("init-db").set_defaults(func=cmd_init_db)

    run = sub.add_parser("run")
    run.add_argument("--job", type=int, required=True)
    run.set_defaults(func=cmd_run)

    quick = sub.add_parser("quick")
    quick.add_argument("--location", action="append", required=True, help="repeat for several locations")
    quick.add_argument("--categories", nargs="+", default=["Restaurants"])
    quick.add_argument("--max", type=int, default=5)
    quick.add_argument("--radius", type=int, default=3000)
    quick.add_argument("--mode", choices=["review", "automatic"], default="automatic")
    quick.set_defaults(func=cmd_quick)

    mock = sub.add_parser("mock-site")
    mock.add_argument("--port", type=int, default=5173)
    mock.set_defaults(func=cmd_mock_site)

    args = parser.parse_args()
    (args.func if args.command else cmd_dashboard)(args)    # no command -> dashboard


if __name__ == "__main__":
    main()
