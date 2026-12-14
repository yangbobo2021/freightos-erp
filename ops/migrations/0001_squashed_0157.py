# SPDX-FileCopyrightText: 2026 yangbobo2021
"""One DDL pass for new stores only. The frozen migrations below remain part of this baseline."""

from importlib import import_module

from django.conf import settings
from django.db import migrations
from django.db.migrations.operations.base import Operation

HISTORY = (
    "0001_initial",
    "0002_export_records",
    "0003_task_rules",
    "0004_mail_attachments",
    "0005_reviewed_instructions",
    "0006_quote_surcharges",
    "0007_remittance_allocations",
    "0008_enquiry_recall",
    "0009_sailing_notifications",
    "0010_global_offices",
    "0011_freight_profiles",
    "0012_decision_evidence",
    "0013_weight_breaks",
    "0014_air_capacity",
    "0015_air_qualifications",
    "0016_flight_tallies",
    "0017_linked_tasks",
    "0018_commercial_orders",
    "0019_supply_planning",
    "0020_carrier_allotments",
    "0021_quote_capacity_basis",
    "0022_maritime_bookings",
    "0023_maritime_units",
    "0024_sea_papers",
    "0025_trade_dossiers",
    "0026_currency_precision",
    "0027_dwell_assessment",
    "0028_voyage_space",
    "0029_port_agency",
    "0030_agency_accounts",
    "0031_transfer_hubs",
    "0032_hub_profit_sharing",
    "0033_trade_controls",
    "0034_goods_classification",
    "0035_customs_entries",
    "0036_currency_sources",
    "0037_duty_assessments",
    "0038_customs_advances",
    "0039_excise_custody",
    "0040_border_profiles",
    "0041_filing_decisions",
    "0042_cds_transmissions",
    "0043_cds_inbox",
    "0044_advance_reports",
    "0045_parcel_clearance",
    "0046_transit_guarantees",
    "0047_ncts_communication",
    "0048_bonded",
    "0049_warehouse",
    "0050_receiving",
    "0051_restrictions",
    "0052_custody",
    "0053_relay",
    "0054_outbound",
    "0055_pick_wave",
    "0056_carton_plan",
    "0057_packing_and_release",
    "0058_cross_and_restock",
    "0059_cycle_counts",
    "0060_kit_provenance",
    "0061_prior_transfer_lots",
    "0062_reverse_logistics",
    "0063_service_balances",
    "0064_warehouse_billing",
    "0065_handling_equipment",
    "0066_road_carriers",
    "0067_driver_shifts",
    "0068_road_orders",
    "0069_road_intake",
    "0070_routing",
    "0071_road_dispatch",
    "0072_road_receipts",
    "0073_road_issues",
    "0074_field_updates",
    "0075_haul_terms",
    "0076_road_settlements",
    "0077_driver_advice",
    "0078_fleet_energy",
    "0079_rail_network_and_equipment",
    "0080_rail_trains",
    "0081_rail_orders",
    "0082_rail_paths",
    "0083_rail_notes",
    "0084_rail_operations",
    "0085_rail_reception",
    "0086_rail_interruption",
    "0087_rail_data_exchange",
    "0088_rail_carrier_advice",
    "0089_rail_electronic_custody",
    "0090_rail_ecn_exchange",
    "0091_rail_placement",
    "0092_rail_station_tariffs",
    "0093_rail_settlements",
    "0094_river_fleet",
    "0095_river_calls",
    "0096_river_orders",
    "0097_river_loading",
    "0098_river_notices",
    "0099_river_movements",
    "0100_river_changes",
    "0101_river_recovery",
    "0102_river_claims",
    "0103_river_reports",
    "0104_yard_resources",
    "0105_yard_booking",
    "0106_yard_gate",
    "0107_product_scope",
    "0108_retain_controls",
    "0109_freight_billing",
    "0110_account_history",
    "0111_supplier_sources",
    "0112_cost_accrual",
    "0113_payment_review",
    "0114_period_statements",
    "0115_customer_credit",
    "0116_collection_promises",
    "0117_ocean_channels",
    "0118_analysis_views",
    "0119_supplier_credits",
    "0120_task_teams",
    "0121_party_catalogue",
    "0122_transport_opportunities",
    "0123_customer_service_requests",
    "0124_enquiry_replies",
    "0125_customer_quote_releases",
    "0126_air_tracking",
    "0127_air_ground_receipt",
    "0128_inbound_ocean",
    "0129_sea_voyage_event",
    "0130_carrier_handover",
    "0131_carrier_pricing",
    "0132_broker_instructions",
    "0133_customer_notifications",
    "0134_client_access",
    "0135_notice_recipient",
    "0136_paper_exchange",
    "0137_customer_rate",
    "0138_portal_enquiries",
    "0139_portal_offers",
    "0140_client_bookings",
    "0141_packing_list",
    "0142_service_portal",
    "0143_bill_delivery",
    "0144_statement_delivery",
    "0145_receipt_advice",
    "0146_office_links",
    "0147_office_transfers",
    "0148_office_arrivals",
    "0149_office_receipts",
    "0150_decision_reviews",
    "0151_plan_memory",
    "0152_plan_assignments",
    "0153_bill_decisions",
    "0154_office_language",
    "0155_freight_periods",
    "0156_packing_source_proof",
    "0157_packing_lineage",
)


class InitialSchema(Operation):
    """Resolve historical field changes in memory before issuing CREATE TABLE statements."""

    reversible = False
    reduces_to_sql = True

    def state_forwards(self, app_label, state):
        # Resolve historical state without repeatedly rendering a live model graph
        # for each old field/index addition. The five data backfills have no rows
        # to process here. Partial upgrades still run the original migrations.
        state.clear_delayed_apps_cache()
        for name in HISTORY:
            definition = import_module(f"{__package__}.{name}").Migration
            for operation in definition.operations:
                operation.state_forwards(app_label, state)

    def database_forwards(self, app_label, schema_editor, from_state, to_state):
        for model in to_state.apps.get_app_config(app_label).get_models():
            if self.allow_migrate_model(schema_editor.connection.alias, model):
                schema_editor.create_model(model)

    def describe(self):
        return "Create the Portfold schema through migration 0157"


class Migration(migrations.Migration):
    initial = True
    replaces = [("ops", name) for name in HISTORY]
    dependencies = [migrations.swappable_dependency(settings.AUTH_USER_MODEL)]
    operations = [InitialSchema()]
