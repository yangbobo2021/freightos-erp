# SPDX-FileCopyrightText: 2026 yangbobo2021
from rest_framework.routers import SimpleRouter

from .commercial import Customers, Quotes, Rates
from .documents import Documents, Inbound
from .finance import Charges
from .transport import Consols, Containers, Shipments
from .workflow import Rules, Tasks

router = SimpleRouter()
router.register("shipments", Shipments)
router.register("consols", Consols)
router.register("containers", Containers)
router.register("tasks", Tasks)
router.register("rules", Rules)
router.register("charges", Charges)
router.register("customers", Customers)
router.register("rates", Rates)
router.register("quotes", Quotes)
router.register("documents", Documents)
router.register("inbox", Inbound)
urlpatterns = router.urls
