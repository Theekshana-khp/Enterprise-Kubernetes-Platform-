from __future__ import annotations

import argparse
import asyncio
import getpass
import json
import logging
import os
import sys

from .client import register, run_forever, stored_status, validate_backend_url
from .config import clear_config, save_config


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="orbit-agent", description="Connect ORBIT to Minikube or Kind on this computer")
    sub = parser.add_subparsers(dest="command", required=True)
    pair = sub.add_parser("register", help="Pair this agent with an ORBIT account")
    pair.add_argument("--backend-url", required=True, help="ORBIT API origin, such as https://orbit.example.com")
    pair.add_argument("--name", default=f"ORBIT agent on {os.environ.get('COMPUTERNAME') or os.environ.get('HOSTNAME') or 'this computer'}")
    sub.add_parser("run", help="Run the outbound agent polling loop")
    sub.add_parser("status", help="Show local registration status")
    sub.add_parser("logout", help="Remove this host's stored agent credential")
    return parser


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    args = _parser().parse_args()
    try:
        if args.command == "register":
            url = validate_backend_url(args.backend_url)
            pairing_code = getpass.getpass("Paste the short-lived ORBIT pairing code (input hidden): ").strip()
            if not pairing_code:
                raise ValueError("Pairing code cannot be empty")
            result = asyncio.run(register(url, pairing_code, args.name))
            save_config({"backend_url": url, "agent_token": result["agent_token"], "agent_id": result["agent_id"], "token_expires_at": result["expires_at"]})
            print(f"Agent paired as id {result['agent_id']} and is awaiting approval in ORBIT.")
            print("Credential stored for the current user with platform-specific protection.")
        elif args.command == "run":
            asyncio.run(run_forever())
        elif args.command == "status":
            print(json.dumps(stored_status(), indent=2))
        elif args.command == "logout":
            clear_config()
            print("Local agent credential removed. Revoke the agent in ORBIT to invalidate its backend credential.")
    except KeyboardInterrupt:
        print("Agent stopped.")
    except Exception as exc:
        print(f"ORBIT Local Agent: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc


if __name__ == "__main__":
    main()
