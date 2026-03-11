import argparse
import logging
from pathlib import Path

from runtime.bootstrap.schema import ensure_schema_registry_populated
from server.app import app
from utils.config import get_config


ensure_schema_registry_populated()


def main():
    import uvicorn

    cfg = get_config()

    parser = argparse.ArgumentParser(description="DevAll Workflow Server")
    parser.add_argument(
        "--host",
        type=str,
        default=cfg.server.host,
        help=f"Server host (default: {cfg.server.host})"
    )
    parser.add_argument(
        "--port",
        type=int,
        default=cfg.server.port,
        help=f"Server port (default: {cfg.server.port})"
    )
    parser.add_argument(
        "--log-level",
        choices=["debug", "info", "warning", "error", "critical"],
        default=cfg.server.log_level,
        help=f"Log level (default: {cfg.server.log_level})"
    )
    parser.add_argument(
        "--reload",
        action="store_true",
        default=cfg.server.reload,
        help="Enable auto-reload for development"
    )

    args = parser.parse_args()

    # Ensure log directory exists
    log_dir = Path(cfg.paths.log_dir)
    log_dir.mkdir(exist_ok=True)

    # Configure logging
    logging.basicConfig(
        level=getattr(logging, args.log_level.upper()),
        format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
        handlers=[
            logging.FileHandler(log_dir / "server.log"),
            logging.StreamHandler()
        ]
    )

    logging.getLogger("watchfiles").setLevel(logging.WARNING)
    logger = logging.getLogger(__name__)
    logger.info(f"Starting DevAll Workflow Server on {args.host}:{args.port}")

    # Launch the server
    uvicorn.run(
        "server.app:app",
        host=args.host,
        port=args.port,
        reload=args.reload,
        log_level=args.log_level,
        ws="wsproto",
    )


if __name__ == "__main__":
    main()
