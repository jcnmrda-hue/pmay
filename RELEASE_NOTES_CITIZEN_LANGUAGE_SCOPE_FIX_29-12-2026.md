# Citizen Status Lookup — Language Scope Fix

## Issue
Opening a public Citizen Status Lookup search and selecting a matching application raised `NameError: name 'lang' is not defined`. The public Citizen route intentionally skips the authenticated officer sidebar, but the selected language variable had previously only been assigned inside that sidebar.

## Fix
Initialize `lang` from `st.session_state["pmay_language"]` (defaulting to English) before the access-mode branch. The officer language selector can still override it for authenticated sessions. Citizen lookup, privacy masking, search behavior, and officer authentication are otherwise unchanged.

## Installation
Replace `app.py` and the listed test file in the existing project, or apply the patch ZIP over the project folder. Do not replace the live `data/pmay_integrated.db`, `data/security/pmay_pii.key`, or other local data files. Restart the app after applying.
