"""Lets an admin describe a source in their own words, spoken or typed: the AI model
sorts them into descriptions, business terms and links, and the admin checks those."""

from datalyst.services.describing.service import DescribingService

__all__ = ["DescribingService"]
