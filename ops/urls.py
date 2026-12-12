# SPDX-FileCopyrightText: 2026 yangbobo2021
from rest_framework.routers import SimpleRouter

from .commercial import Customers, Quotes, Rates

router = SimpleRouter()
router.register("customers", Customers)
router.register("rates", Rates)
router.register("quotes", Quotes)
urlpatterns = router.urls
