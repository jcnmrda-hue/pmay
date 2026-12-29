# Citizen Lookup Language NameError Fix

## Apply the patch
1. Stop the PMAY Streamlit application.
2. Extract this ZIP into the existing project parent folder (the folder that contains `PMAY_NMRDA_v9_5_3`) and allow `app.py` to be replaced.
3. The ZIP also contains the regression test and release note.
4. Restart the application using the existing `run_windows.bat`.
5. Open Citizen Services, search for an application, and select the matching result.

## Important
This is a code-only patch. It does not include or replace your database, encryption key, uploaded Excel files, officer credentials, or Streamlit secrets. Keep your existing `data/pmay_integrated.db`, `data/security/pmay_pii.key`, and `.streamlit/secrets.toml` unchanged.
