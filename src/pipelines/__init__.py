"""Project pipeline entry points."""

from .kenny_inventory_pipeline import KennyInventoryPipeline
from .opportunity_pipeline import OpportunityPipeline, pick_recent_vehicle

__all__ = ["KennyInventoryPipeline", "OpportunityPipeline", "pick_recent_vehicle"]
