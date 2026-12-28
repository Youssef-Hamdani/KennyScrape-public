"""Compatibility shim for the opportunity pipeline module."""

from pipelines.opportunity_pipeline import OpportunityPipeline, pick_recent_vehicle

__all__ = ["OpportunityPipeline", "pick_recent_vehicle"]
