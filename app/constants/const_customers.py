# What an area says when the customer it is for is missing or inactive.

from dataclasses import dataclass


@dataclass(frozen=True)
class CustomerMessages:
    notFound: str
    inactive: str
