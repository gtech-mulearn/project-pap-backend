"""Staff accounts: password sign-in, JSON Web Tokens, 2FA, roles, and the user admin API.

There is no sign-up. The database manager creates the first admin once
(`python manage.py create_admin`); admins create every other account and grant its roles.
Readers and collectors never sign in. See api-staff-edits-frontend.md, "Signing in".
"""
