"""CLI entry for the local UI bridge. The Next.js app runs separately on port 3000."""

from outreach.bridge import DEFAULT_PORT, HOST, serve

__all__ = ["DEFAULT_PORT", "HOST", "serve"]
