# The customer a hold, dispatch or offer is for must exist and be active; each
# area says so in its own words.

from app.constants.const_customers import CustomerMessages
from app.core.errors.domain import ValidationError
from app.models.model_masters import Customer
from app.repositories.repo_masters import PartyRepositoryInf

CUSTOMER_FIELD = "customerId"


# Raises ValidationError (field customerId) for a missing or inactive customer.
async def activeCustomer(
    customers: PartyRepositoryInf[Customer], customerId: int, messages: CustomerMessages
) -> Customer:
    customer = await customers.getById(customerId)
    if customer is None:
        raise ValidationError.ofField(CUSTOMER_FIELD, messages.notFound)
    if not customer.isActive:
        raise ValidationError.ofField(CUSTOMER_FIELD, messages.inactive)
    return customer
