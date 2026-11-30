"""
The collector for firmware information is implemented in the FirmwareCollector class.
The collect method retrieves the firmware information from the Redfish API and adds it to the firmware metrics.
The collect method is called by the collect method of the RedfishMetricsCollector class.
The __enter__ and __exit__ methods are used to manage the lifecycle of the FirmwareCollector class.
"""

import logging
from re import search

from prometheus_client.core import GaugeMetricFamily

# Names that identify the firmware collection resource rather than an individual
# component (e.g. Bull BullSequana reports Name="Software Inventory" for every
# entry). When matched, fall back to the item's Id for a meaningful label.
_GENERIC_FW_NAMES = frozenset({"software inventory"})


class FirmwareCollector:
    """
    Collects firmware information from the Redfish API.
    """

    def __enter__(self):
        return self

    def __init__(self, redfish_metrics_collector):

        self.col = redfish_metrics_collector

        self.fw_metrics = GaugeMetricFamily(
            "redfish_firmware",
            "Redfish Server Monitoring Firmware Data",
            labels=self.col.labels,
        )

    def collect(self):
        """
        Collects firmware information from the Redfish API.
        """

        logging.info("Target %s: Get the firmware information.", self.col.target)

        fw_collection = self.col.connect_server(
            "/redfish/v1/UpdateService/FirmwareInventory"
        )
        if not fw_collection:
            logging.warning("Target %s: Cannot get Firmware data!", self.col.target)
            return

        for fw_member in fw_collection['Members']:
            fw_member_url = fw_member['@odata.id']
            # only look at entries on a Dell server if the device is marked as installed
            if (search(".*Dell.*", self.col.manufacturer) and ("Installed" in fw_member_url)) or not search(".*Dell.*", self.col.manufacturer):
                fw_item = self.col.connect_server(fw_member_url)
                if not fw_item:
                    continue

                item_name = fw_item['Name'].split(",", 1)[0]
                # Id is unique within the FirmwareInventory collection. Required to prevent
                # duplicate-labelset collisions when several components share a name
                # (e.g. multiple PSUs, NICs of the same model).
                item_id = fw_item.get("Id") or "unknown"
                # Some vendors (e.g. Bull BullSequana) report the collection's own name
                # ("Software Inventory") as each item's Name instead of the component name.
                # Fall back to the Id which carries the meaningful label in those cases.
                if item_name.lower() in _GENERIC_FW_NAMES:
                    item_name = item_id
                current_labels = {
                    "item_name": item_name,
                    "item_id": item_id,
                }

                if self.col.manufacturer == 'Lenovo':
                    # Lenovo has always Firmware: in front of the names, let's remove it
                    item_name = fw_item['Name'].replace('Firmware:','')
                    current_labels.update({"item_name": item_name})

                current_labels.update({"serial": fw_item.get('SerialNumber') or 'n/a'})

                if "Manufacturer" in fw_item:
                    manufacturer = fw_item["Manufacturer"]
                    current_labels["item_manufacturer"] = (
                        "n/a" if manufacturer is None else manufacturer
                    )

                if "Version" in fw_item:
                    version = fw_item['Version']
                    # Some BMCs (Fujitsu iRMC, HPE iLO) pad version strings with
                    # trailing whitespace; trim it so equivalent versions don't
                    # produce different time series across vendors.
                    if isinstance(version, str):
                        version = version.strip()
                    # An empty string is intentionally kept (rather than dropped)
                    # so vendor reporting gaps are visible in the metrics — the
                    # series will appear with version="" and can be alerted on.
                    if version != "N/A" and version is not None:
                        current_labels.update({"version": version})
                        current_labels.update(self.col.labels)
                        self.fw_metrics.add_sample(
                            "redfish_firmware",
                            value=1,
                            labels=current_labels
                        )

    def __exit__(self, exc_type, exc_val, exc_tb):
        if exc_tb is not None:
            logging.exception(
                "Target %s: An exception occured in {exc_tb.f_code.co_filename}:{exc_tb.tb_lineno}",
                self.col.target
            )
