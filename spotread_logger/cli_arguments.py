"""Command line values that logging and chart mode share."""

import argparse

DEFAULT_SERVE_PORT = 8080


def parse_port(value: str) -> int:
    try:
        port = int(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError("port must be an integer from 1 to 65535") from error
    if port < 1 or port > 65535:
        raise argparse.ArgumentTypeError("port must be an integer from 1 to 65535")
    return port
