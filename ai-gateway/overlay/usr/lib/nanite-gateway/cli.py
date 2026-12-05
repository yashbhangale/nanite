"""Configure and use the Nanite AI gateway."""

import argparse
import getpass
import json
import sys

from nanite_ai import AIError, GatewayClient
from providers import SPECS
from router import Router
from server import serve
from settings import GatewayError, alias_name, secret_tool


def parser():
    cli = argparse.ArgumentParser(prog="nanite-ai", description="Configure and use the Nanite AI gateway.")
    commands = cli.add_subparsers(dest="command", required=True)
    provider = commands.add_parser("provider", help="Manage providers")
    provider_actions = provider.add_subparsers(dest="action", required=True)
    add = provider_actions.add_parser("add", help="Add a provider or replace its settings")
    add.add_argument("name", type=alias_name)
    add.add_argument("kind", choices=sorted(SPECS))
    add.add_argument("--model", action="append", dest="models", help="Native model or deployment ID. Repeat to add more.")
    add.add_argument("--endpoint", help="Optional base URL")
    add.add_argument("--timeout", type=int, help="Request timeout in seconds")
    add.add_argument("--region", help="AWS region")
    add.add_argument("--aws-profile", help="AWS profile from the shared credential chain")
    add.add_argument("--api-version", help="Azure OpenAI API version")
    add.add_argument("--api-key-env", help="Read the API key from this environment variable")
    add.add_argument("--azure-ad-token-env", help="Read the Azure AD token from this environment variable")
    add.add_argument("--input-usd-per-million", type=float)
    add.add_argument("--output-usd-per-million", type=float)
    provider_actions.add_parser("list", help="Display providers without credentials")
    remove = provider_actions.add_parser("remove", help="Remove a provider's configuration")
    remove.add_argument("name", type=alias_name)
    test = provider_actions.add_parser("test", help="Test discovery, or request a short response with --model")
    test.add_argument("name", type=alias_name)
    test.add_argument("--model", help="Send one inference request using this native model ID")
    discover = provider_actions.add_parser("discover", help="Query available models from a provider")
    discover.add_argument("name", type=alias_name)
    discover.add_argument("--save", action="store_true", help="Add these models to the local catalog")

    key = commands.add_parser("key", help="Manage credentials in the desktop keyring")
    key_actions = key.add_subparsers(dest="action", required=True)
    for action in ("set", "clear"):
        credentials = key_actions.add_parser(action)
        credentials.add_argument("name", type=alias_name)
        credentials.add_argument("--field", choices=("api_key", "azure_ad_token"), default="api_key")
        if action == "set":
            credentials.add_argument("--stdin", action="store_true", help="Read the secret from standard input")
    default = commands.add_parser("default", help="Show or set the default provider:model")
    default.add_argument("model", nargs="?")
    default.add_argument("--clear", action="store_true")
    fallback = commands.add_parser("fallback", help="Show or set the ordered default-route fallbacks")
    fallback.add_argument("models", nargs="*")
    fallback.add_argument("--clear", action="store_true")
    commands.add_parser("models", help="List models available to Nanite applications")
    commands.add_parser("usage", help="Show measured tokens and estimated USD by model")
    chat = commands.add_parser("chat", help="Send a text prompt and stream the answer")
    chat.add_argument("prompt", nargs="?", help="Defaults to standard input")
    chat.add_argument("--model", default="default")
    chat.add_argument("--max-tokens", type=int)
    commands.add_parser("serve", help=argparse.SUPPRESS)
    return cli


def provider_command(router, args):
    settings = router.settings
    if args.action == "add":
        provider = {
            name: value for name, value in vars(args).items()
            if name not in {"command", "action", "name"} and value is not None
        }
        settings.update(lambda values: values["providers"].update({args.name: provider}))
    elif args.action == "list":
        values = settings.read()
        providers = {"ollama": settings.provider(values, "ollama"), **values["providers"]}
        print(json.dumps(providers, indent=2))
    elif args.action == "remove":
        def remove(values):
            if args.name not in values["providers"]:
                raise GatewayError(f"No configured provider named {args.name}.")
            values["providers"].pop(args.name)
            if values["default"] and values["default"].startswith(f"{args.name}:"):
                values["default"] = None
                values["fallback"] = []
            else:
                values["fallback"] = [
                    route for route in values["fallback"] if not route.startswith(f"{args.name}:")
                ]
        settings.update(remove)
    elif args.action == "test" and args.model:
        for fragment in GatewayClient().stream(
            f"{args.name}:{args.model}", [{"role": "user", "content": "Reply with OK."}], max_tokens=32
        ):
            print(fragment, end="", flush=True)
        print()
    else:
        values = settings.read()
        provider = settings.provider(values, args.name)
        models = router.discover(args.name, provider)
        if models is None:
            raise GatewayError("Model discovery is unavailable for this provider. Supply a deployment ID to provider test --model.")
        if args.action == "discover" and args.save:
            def save(current):
                if settings.provider(current, args.name) != provider:
                    raise GatewayError("The provider changed during discovery. Retry with the current settings.")
                current["providers"][args.name] = {**provider, "models": list(dict.fromkeys([
                    *provider.get("models", []), *models,
                ]))}
            settings.update(save)
        if args.action == "test":
            print(f"Connection succeeded. Found {len(models)} model(s).")
        else:
            print("\n".join(models))


def key_command(settings, args):
    provider = settings.provider(settings.read(), args.name)
    if provider["kind"] == "bedrock" or (provider["kind"] != "azure" and args.field == "azure_ad_token"):
        raise GatewayError("This provider does not use that keyring credential.")
    if args.action == "clear":
        secret_tool("clear", args.name, args.field)
        return
    if not args.stdin and not sys.stdin.isatty():
        raise GatewayError("Enter the credential from a terminal or use --stdin.")
    value = sys.stdin.read(16_385).strip() if args.stdin else getpass.getpass("Credential: ").strip()
    if not value or len(value) > 16_384 or any(char in value for char in ("\n", "\r", "\0")):
        raise GatewayError("Enter a non-empty credential on one line.")
    secret_tool("store", args.name, args.field, value)


def main():
    router = Router()
    settings = router.settings
    try:
        args = parser().parse_args()
        if args.command == "serve":
            serve()
        elif args.command == "provider":
            provider_command(router, args)
        elif args.command == "key":
            key_command(settings, args)
        elif args.command == "default":
            if args.clear:
                settings.update(lambda values: values.update(default=None, fallback=[]))
            elif args.model:
                settings.update(lambda values: values.update(default=args.model))
            else:
                print(settings.read()["default"] or "Automatic local Ollama model")
        elif args.command == "fallback":
            if args.clear or args.models:
                settings.update(lambda values: values.update(fallback=[] if args.clear else args.models))
            else:
                print("\n".join(settings.read()["fallback"]))
        elif args.command == "models":
            print("\n".join(GatewayClient().models()))
        elif args.command == "usage":
            print(json.dumps(router.usage.summary(), indent=2))
        elif args.command == "chat":
            prompt = args.prompt if args.prompt is not None else sys.stdin.read(1_048_576)
            if not prompt.strip():
                raise GatewayError("Enter a chat prompt.")
            for fragment in GatewayClient().stream(
                args.model, [{"role": "user", "content": prompt}], args.max_tokens
            ):
                print(fragment, end="", flush=True)
            print()
    except (AIError, GatewayError, OSError) as exc:
        print(f"nanite-ai: {exc}", file=sys.stderr)
        return 1
    return 0
