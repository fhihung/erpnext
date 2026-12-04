"""Thin wrapper so `bench execute erpnext.setup.import_customers_suppliers.main` works."""

from scripts.import_customers_suppliers import main

__all__ = ["main"]
