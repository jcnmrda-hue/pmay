PMAY NMRDA v9.5.3 — NOC SAVE + BULK PAYMENT GENERATION UPDATE

Use INSTALL_NOC_PAYMENT_BULK_AND_DUPLICATE_PROTECTION_MR.md for steps.
Patch files:
  app.py
  payment_installment_workflow.py
  payment_generation_export.py
  data/reference/payment_generation_template.xlsx
  tests/test_payment_installment_workflow.py
  tests/test_noc_payment_latest_ui.py

Do not copy a database or Aadhaar encryption key from any full snapshot into an existing live project.
