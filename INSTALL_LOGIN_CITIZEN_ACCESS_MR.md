# PMAY NMRDA — Officer Login आणि Citizen Services

## बदल
- अॅप सुरू होताच थेट Executive Dashboard न उघडता Access Selection स्क्रीन दिसते.
- Officer Login शिवाय Dashboard, NOC, Taluka Mapping, Geo-tagging, Payment, Reports आणि Excel Import उघडत नाहीत.
- Citizen Services स्वतंत्रपणे Login शिवाय Application Status Lookup साठी उपलब्ध आहेत.
- Officer Login झाल्यावर sidebar मध्ये Logout पर्याय उपलब्ध आहे.
- कोणताही default username/password ठेवलेला नाही.

## Credentials सेट करणे (Windows)
अॅप सुरू करण्यापूर्वी environment variables सेट करा:
- `PMAY_OFFICER_USERNAME`
- `PMAY_OFFICER_PASSWORD`

किंवा `.streamlit/secrets.toml` मध्ये:
```toml
pmay_officer_username = "your-authorized-username"
pmay_officer_password = "use-a-strong-secret-password"
```

Secrets फाइल सार्वजनिक/शेअर केलेल्या ZIP मध्ये ठेवू नका. HTTPS, नेटवर्क access restriction आणि अधिकृत deployment security controls लागू करा.
