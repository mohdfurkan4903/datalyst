"""Says in plain English what an answer's rows show. The model only words it: what has
to be calculated is calculated here, and a text with a number that isn't in the data is
not used."""

from datalyst.agent.wording.writer import AnswerWriter

__all__ = ["AnswerWriter"]
