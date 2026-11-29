"""Run with python -m vektale_brain or vektale-brain."""
import argparse
import json
import sys
from . import Brain, GenerationRequest, capabilities
from .identity import identity_metadata


def main(argv=None):
    parser = argparse.ArgumentParser(description="Local-only VEKTALE Brain SDK")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("capabilities")
    sub.add_parser("identity", help="Show deterministic VEKTALE Brain identity metadata")
    gen = sub.add_parser("generate")
    gen.add_argument("prompt")
    gen.add_argument("--model", default="feather-0.5b")
    gen.add_argument("--duration", type=float, default=15)
    gen.add_argument("--render", action="store_true")
    gen.add_argument("--narrate", action="store_true")
    gen.add_argument("--voice", default=None)
    gen.add_argument("--connected", action="store_true")
    gen.add_argument("--memes", action="store_true")
    gen.add_argument("--root", default="brain-output")
    api = sub.add_parser("serve")
    api.add_argument("--port", type=int, default=8765)
    api.add_argument("--root", default="brain-output")
    args = parser.parse_args(argv)
    try:
        if args.command == "capabilities":
            print(json.dumps(capabilities(), indent=2))
        elif args.command == "identity":
            print(json.dumps(identity_metadata(), indent=2))
        elif args.command == "generate":
            request = GenerationRequest(
                args.prompt, args.model, args.duration, args.render, args.narrate,
                memes=args.memes, connected=args.connected, voice=args.voice,
            )
            print(Brain(args.root).generate(request))
        else:
            from .api import serve
            serve(Brain(args.root), port=args.port)
        return 0
    except (ValueError, RuntimeError, OSError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
