# Release note – Verified-only Taluka/Village panel

This release embeds the daily GPS Village `.xlsx` uploader at the top of **Taluka-wise Progress**. The separate `Upload GPS Village Taluka Reference` Streamlit route has been removed. The same panel contains the one-time DPR 1–6 initial reference section.

Taluka/Village dashboard totals, mapped/unmapped counts, village counts and coverage percentages include only current resolved `Verified` PMAY applications. `Rejected`, `Withdrawn`, `Pending`, `Not Verified`, `Received` and other application statuses are excluded.

Daily GPS is matched by exact application-site coordinate to a unique point label; the point pair must be Nagpur district and match the NMRDA 691-village master. Construction-stage event coordinates are not used as application-site fallback. Existing different Taluka/Village values in Applications or Beneficiary Master are marked as conflicts and never overwritten without explicit approval. Every update is audited with old Application and Beneficiary Master values.

DPR baseline is matched on exact Application Number, is limited to Verified applications and preserves existing different location values for review. Legacy mapping tables and production records are not deleted.
